"""The safety Gate: every control action passes here (spec §6). It validates against the live
printer state and the configured caps, refuses start/heat/move from the MCP, de-duplicates
retries by request_id, sends through PrinterLink and writes exactly one audit row per call."""

from __future__ import annotations

import asyncio
import contextlib
import sqlite3
import time
from typing import Any

from .cc2 import methods
from .cc2.link import PrinterError, PrinterTimeout
from .cc2.state import PrinterState
from .config import Settings
from .db import log_action
from .power_rules import FRESH_S, PowerHold

APP_ONLY = {"start", "temps", "home", "jog", "load", "unload"}  # start, heat or move (home/load heat)
IDLE_ONLY = {"home", "jog", "load", "unload", "start", "render_timelapse"}   # rendering is not start/heat/move, but not during a print
MAX_JOG_MM = 50
DEDUP_SECONDS = 10.0


class SafetyError(Exception):
    """Refused before anything was sent to the printer. `code` is the stable API error code."""

    def __init__(self, message: str = "", code: str = "refused") -> None:
        super().__init__(message)
        self.code = code


class Gate:
    def __init__(self, link: Any, db: sqlite3.Connection, settings: Settings) -> None:
        self.link, self.db, self.settings = link, db, settings
        self._recent: dict[str, tuple[float, dict]] = {}
        # Homing preheats the nozzle to 140 °C and leaves it there. If it was off before, turn it
        # off again once the printer has sat idle for settle_s (it can run a second homing pass).
        self.settle_s, self.poll_s, self.max_wait_s = 15.0, 0.5, 300.0
        self._after_home: asyncio.Task | None = None
        self._temps_gen = 0
        self.hold = PowerHold()  # no power-off while a print is being sent or started

    async def run(self, action: str, params: dict, source: str, request_id: str | None = None) -> dict:
        params = dict(params or {})
        now = time.monotonic()
        self._recent = {k: v for k, v in self._recent.items() if now - v[0] < DEDUP_SECONDS}
        if request_id and request_id in self._recent:
            log_action(self.db, action, params, source, True, error="duplicate request_id, not resent")
            return self._recent[request_id][1]
        nozzle_was_off = not self.link.state.nozzle_target
        try:
            with self.hold if action == "start" else contextlib.nullcontext():
                result = await self._run(action, params, source)
        except PrinterTimeout as e:
            log_action(self.db, action, params, source, False,
                       error=f"{e}; the printer may still be doing it - check its status before retrying")
            raise
        except (SafetyError, PrinterError) as e:
            log_action(self.db, action, params, source, False, error=str(e))
            raise
        except Exception as e:  # noqa: BLE001 - still audited, then surfaced
            log_action(self.db, action, params, source, False, error=f"{type(e).__name__}: {e}")
            raise
        log_action(self.db, action, params, source, True)
        if action == "temps":
            self._temps_gen += 1
        if action == "home" and nozzle_was_off:
            if self._after_home:
                self._after_home.cancel()
            self._after_home = asyncio.create_task(self._nozzle_off_after_home(self._temps_gen))
        if request_id:
            self._recent[request_id] = (now, result)
        return result

    async def _nozzle_off_after_home(self, gen: int) -> None:
        start, idle_since = time.monotonic(), None
        while True:
            await asyncio.sleep(self.poll_s)
            now, s = time.monotonic(), self.link.state
            if self._temps_gen != gen or not s.online or s.state in ("printing", "paused"):
                return  # someone chose a temperature, or the printer moved on: leave it
            if now - start > self.max_wait_s:
                return
            if s.state != "idle":
                idle_since = None
                continue
            idle_since = idle_since or now
            if now - idle_since >= self.settle_s:
                break
        if not self.link.state.nozzle_target:
            return
        params = {"nozzle": 0, "reason": "homing left it at 140 °C"}
        with contextlib.suppress(Exception):
            try:
                await self.link.request(*methods.build("temps", nozzle=0))
            except PrinterError as e:
                log_action(self.db, "temps", params, "auto", False, error=str(e))
                return
            log_action(self.db, "temps", params, "auto", True)

    # --- policy ---------------------------------------------------------------------------------

    def _check_state(self, action: str, s: PrinterState) -> None:
        if not s.online:
            raise SafetyError("printer offline", "printer_offline")
        age = getattr(getattr(self, "link", None), "heard_age", None)
        if callable(age) and age() > FRESH_S:
            raise SafetyError(f"no news from the printer for {age():.0f} s; its status may be out of date, so nothing was sent",
                              "telemetry_stale")
        if action in IDLE_ONLY and s.state != "idle":
            raise SafetyError(f"{action} needs the printer idle; it is {s.state}")

    async def _run(self, action: str, p: dict, source: str) -> dict:
        if action in APP_ONLY and source != "app":
            raise SafetyError(f"{action} starts, heats or moves the printer: only the app may do that")
        s: PrinterState = self.link.state
        self._check_state(action, s)
        try:
            if action == "start":
                return await self._start(p)
            method, params = self._build(action, p, s)
        except (ValueError, TypeError, KeyError) as e:
            raise SafetyError(f"bad {action} request: {e}") from None
        return await self.link.request(method, params)

    def _build(self, action: str, p: dict, s: PrinterState) -> tuple[int, dict]:
        if action == "pause":
            if s.state != "printing":
                raise SafetyError(f"nothing to pause; printer is {s.state}")
            return methods.build("pause")
        if action == "resume":
            if s.state != "paused":
                raise SafetyError(f"nothing to resume; printer is {s.state}")
            return methods.build("resume")
        if action == "cancel":
            if s.state not in ("printing", "paused"):
                raise SafetyError(f"nothing to cancel; printer is {s.state}")
            return methods.build("stop")
        if action == "light":
            return methods.build("light", on=bool(p["on"]))
        if action == "auto_refill":
            return methods.build("auto_refill", on=bool(p["on"]))
        if action == "fans":
            return methods.build("fan", name=p["name"], percent=float(p["percent"]))
        if action == "speed":
            return methods.build("speed", mode=int(p["mode"]))
        if action == "temps":
            nozzle, bed = p.get("nozzle"), p.get("bed")
            self._cap("nozzle", nozzle, self.settings.max_nozzle_c)
            self._cap("bed", bed, self.settings.max_bed_c)
            return methods.build("temps", nozzle=nozzle, bed=bed)
        if action == "home":
            return methods.build("home", axes=p.get("axes", "xyz"))
        if action == "jog":
            axis = str(p.get("axis", ""))
            if len(axis) != 1 or axis not in (s.homed_axes or ""):
                raise SafetyError(f"home {axis.upper()} before moving it")
            mm = float(p["mm"])
            if abs(mm) > MAX_JOG_MM:
                raise SafetyError(f"jog steps are limited to {MAX_JOG_MM} mm")
            return methods.build("jog", axis=p["axis"], mm=mm if mm != int(mm) else int(mm))
        if action in ("load", "unload"):
            return methods.build(action, tray=int(p["tray"]))
        if action == "render_timelapse":
            return methods.build("render_timelapse", url=str(p["url"]))
        if action == "delete":
            if s.filename and p["filename"] == s.filename and s.state in ("printing", "paused"):
                raise SafetyError(f"{p['filename']} is printing; stop the print before deleting it")
            return methods.build("delete", filename=p["filename"])
        raise SafetyError(f"unknown action {action!r}")

    @staticmethod
    def _cap(name: str, value, cap: int) -> None:
        if value is None:
            return
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= cap:
            raise SafetyError(f"{name} temperature must be 0-{cap} C, got {value}")

    async def _start(self, p: dict) -> dict:
        filename, slot_map = p["filename"], list(p.get("slot_map") or [])
        detail = await self.link.request(*methods.build("file_detail", filename=filename))
        tools = sorted({c["t"] for c in detail.get("color_map") or []})
        mapped = {m["t"]: m for m in slot_map}
        missing = [f"t{t}" for t in tools if t not in mapped]
        if missing:
            raise SafetyError(f"map every colour to a CANVAS slot first (unmapped: {', '.join(missing)})")
        s: PrinterState = self.link.state  # re-read: the state may have changed while we waited
        self._check_state("start", s)
        trays = {(c.canvas_id, c.tray_id): c for c in s.canvas}
        for t in tools:
            m = mapped[t]
            slot = trays.get((m.get("canvas_id", 0), m.get("tray_id")))
            if slot is None or slot.status == 0:
                tray = m.get("tray_id")
                label = f"slot {tray + 1}" if isinstance(tray, int) else "an unknown slot"
                raise SafetyError(f"t{t} is mapped to {label}, which is empty")
        method, params = methods.build("start", filename=filename, slot_map=slot_map,
                                       timelapse=bool(p.get("timelapse")), bed_level=bool(p.get("bed_level", True)))
        return await self.link.request(method, params)
