"""Printer state model: merge the 1002 full status, 2005 CANVAS and 6000 deltas, then parse
into an immutable PrinterState. Pure, no I/O. Field names verified on fw 02.01.01.13."""

from __future__ import annotations
import dataclasses
import json

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import quote

STATUS_NAMES = {0: "initializing", 1: "idle", 2: "printing", 3: "loading filament",
                4: "unloading filament", 5: "auto leveling", 6: "PID calibrating",
                7: "resonance testing", 8: "self checking", 9: "updating", 10: "homing",
                11: "file transferring", 12: "creating timelapse", 13: "extruder operating",
                14: "emergency stop", 15: "power loss recovery"}

# Names for logs and the UI only; nothing branches on them. Verified = seen in tests/fixtures/cc2.
# The rest come from SlicePilot (unverified until a real capture, see docs/cc2-protocol.md).
SUB_STATUS_NAMES = {
    2901: "auto-level start", 2902: "auto-level done",                     # verified in fixtures
    2077: "completed", 2505: "paused variant (unverified)",
    1096: "listed by SlicePilot, meaning unknown", 1906: "listed by SlicePilot, meaning unknown",
}
MACHINE_STATUS_NAMES = {5: "auto leveling (standalone)", 26: "idle variant (unverified)"}

# machine_status.exception_status codes. From the elegoo-link SDK table as quoted by the elegoo-homeassistant
# docs: names only, NOT yet seen on this printer (109 and 1026 are the two its docs give as examples).
EXCEPTION_NAMES = {109: "filament runout", 1026: "no bed mesh (levelling needed)"}

# error_code in a method reply. Same source and caveat; 1003 and 0 are measured, the rest are from the table.
API_ERROR_NAMES = {
    1000: "access code rejected", 1001: "unknown method", 1002: "folder cannot be opened",
    1003: "invalid parameter", 1004: "file write failed (disk full?)", 1008: "empty reply",
    1009: "printer busy", 1010: "no print running", 1012: "print task not found",
    1021: "file not found on the printer", 1026: "no bed mesh (levelling needed)",
    9000: "upload offset mismatch", 9001: "file cannot be opened", 9002: "file write error",
    9004: "upload checksum failed (send it again)", 9007: "path does not exist",
}


def exception_name(code) -> str:
    return EXCEPTION_NAMES.get(code, f"code {code}")


def api_error_name(code) -> str:
    n = API_ERROR_NAMES.get(code)
    return f"{code} ({n})" if n else str(code)


def sub_status_name(code) -> str:
    return SUB_STATUS_NAMES.get(code, f"sub {code}")


def deep_merge(base: dict, delta: dict) -> dict:
    out = dict(base)
    for k, v in delta.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


@dataclass(frozen=True)
class Slot:
    canvas_id: int
    tray_id: int
    material: str
    name: str
    color: str
    status: int  # 0 empty, 1 loaded (pre-loaded), 2 in use?


@dataclass(frozen=True)
class PrinterState:
    online: bool
    state: str
    sub_state: int | None = None
    progress: int | None = None
    filename: str | None = None
    layer: int | None = None
    total_layers: int | None = None
    remaining_s: int | None = None
    finish_at: datetime | None = None
    nozzle_c: float | None = None
    nozzle_target: float | None = None
    bed_c: float | None = None
    bed_target: float | None = None
    chamber_c: float | None = None
    fans: dict[str, int] = field(default_factory=dict)
    speed_mode: int | None = None
    light_on: bool | None = None
    canvas: list[Slot] = field(default_factory=list)
    active_tray: tuple[int, int] | None = None  # (canvas_id, tray_id) currently feeding
    homed_axes: str = ""  # "", "xy", "xyz"; jogging needs xyz
    thumbnail_url: str | None = None
    errors: tuple[int, ...] = ()  # machine_status.exception_status codes
    reason_code: int | None = None  # machine_status.sub_status_reason_code (why it paused etc.)
    extruder_mm: float | None = None  # gcode_move.extruder: filament pushed so far (mm)
    auto_refill: bool | None = None  # canvas_info.auto_refill: swap to a same-filament slot when one runs out
    filament_detected: bool | None = None  # head sensor; reads 0 during CANVAS prints, so not a runout signal
    canvas_seen: str | None = None  # set when the printer is off and `canvas` is the slots as last read (local ISO time)

    @classmethod
    def offline(cls) -> "PrinterState":
        return cls(online=False, state="offline")


def _d(x) -> dict:
    return x if isinstance(x, dict) else {}


def _list(x) -> list:
    return x if isinstance(x, list) else []


def _first(raw: dict, *keys: str) -> dict:
    for k in keys:
        if isinstance(raw.get(k), dict):
            return raw[k]
    return {}


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _codes(x) -> tuple[int, ...]:
    out = []
    for e in _list(x):
        c = e.get("code", e.get("error_code")) if isinstance(e, dict) else e
        if isinstance(c, int) and not isinstance(c, bool):
            out.append(c)
    return tuple(out)


def parse_status(raw: dict, now: datetime) -> PrinterState:
    ms, ps = _d(raw.get("machine_status")), _d(raw.get("print_status"))
    status = ms.get("status")
    print_state = ps.get("state") or ""
    if status == 2 and print_state:
        state = print_state
    else:
        state = STATUS_NAMES.get(status, f"status {status}")
    active = status == 2
    fn = ps.get("filename")
    filename = fn if active and isinstance(fn, str) and fn else None
    remaining = _num(ps.get("remaining_time_sec"))
    ext, bed = _d(raw.get("extruder")), _d(raw.get("heater_bed"))
    move = _first(raw, "gcode_move", "gcode_move_inf")
    chamber = _first(raw, "ztemperature_sensor", "chamber")
    fans = {k: round(_num(v.get("speed")) / 255 * 100)
            for k, v in _d(raw.get("fans")).items() if isinstance(v, dict) and _num(v.get("speed")) is not None}
    led = _d(raw.get("led")).get("status")
    ci = _d(raw.get("canvas_info"))
    slots = [Slot(canvas_id=c.get("canvas_id", 0), tray_id=t.get("tray_id"),
                  material=t.get("filament_type", ""), name=t.get("filament_name", ""),
                  color=t.get("filament_color", ""), status=t.get("status", 0))
             for c in _list(ci.get("canvas_list")) if isinstance(c, dict)
             for t in _list(c.get("tray_list")) if isinstance(t, dict)]
    tray = ci.get("active_tray_id")
    if isinstance(tray, bool):
        tray = None
    return PrinterState(
        online=True, state=state, sub_state=ms.get("sub_status"), progress=_num(ms.get("progress")),
        filename=filename,
        layer=_num(ps.get("current_layer")) if active else None,
        total_layers=_num(ps.get("total_layer")) if active else None,
        remaining_s=remaining if active else None,
        finish_at=now + timedelta(seconds=remaining) if active and remaining else None,
        nozzle_c=_num(ext.get("temperature")), nozzle_target=_num(ext.get("target")),
        bed_c=_num(bed.get("temperature")), bed_target=_num(bed.get("target")),
        chamber_c=_num(chamber.get("temperature")),
        fans=fans, speed_mode=_num(move.get("speed_mode")),
        light_on=None if led is None else led == 1,
        canvas=slots,
        active_tray=(ci.get("active_canvas_id", 0), tray) if isinstance(tray, int) and tray >= 0 else None,
        thumbnail_url=f"/api/files/{quote(filename)}/thumbnail" if filename else None,
        homed_axes=str(_first(raw, "tool_head", "toolhead").get("homed_axes") or ""),
        errors=_codes(ms.get("exception_status")),
        extruder_mm=_num(move.get("extruder")),
        filament_detected=None if _num(ext.get("filament_detected")) is None else bool(ext.get("filament_detected")),
        reason_code=_num(ms.get("sub_status_reason_code")) or None,
        auto_refill=ci.get("auto_refill") if isinstance(ci.get("auto_refill"), bool) else None,
    )


class StatusTracker:
    """Holds the merged raw status. Deltas before the first full status are dropped."""

    def __init__(self) -> None:
        self.raw: dict | None = None
        self._canvas: dict = {}

    def full(self, result: dict) -> None:
        self.raw = deep_merge({"canvas_info": self._canvas} if self._canvas else {}, result)

    def canvas(self, result: dict) -> None:
        self._canvas = _d(result.get("canvas_info"))
        if self.raw is not None:
            self.raw = {**self.raw, "canvas_info": self._canvas}

    def delta(self, result: dict) -> bool:
        if self.raw is None:
            return False
        self.raw = deep_merge(self.raw, result)
        if isinstance(self.raw.get("canvas_info"), dict):
            self._canvas = self.raw["canvas_info"]
        return True

    def state(self, now: datetime) -> PrinterState:
        return PrinterState.offline() if self.raw is None else parse_status(self.raw, now)


class LastCanvas:
    """The slots as last read, kept in the data folder, so an offline printer still shows what is loaded
    (Print later and slicing need it). Live slots always win; the start Gate only runs with the printer online."""

    FILE = "last_canvas.json"

    def __init__(self, data_dir) -> None:
        from pathlib import Path
        self._path = Path(data_dir) / self.FILE
        self._slots: list[Slot] = []
        self._seen: str | None = None
        try:
            d = json.loads(self._path.read_text(encoding="utf-8"))
            self._slots = [Slot(**x) for x in d["slots"]]
            self._seen = str(d["seen"])
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save(self) -> None:
        try:
            self._path.write_text(json.dumps({"seen": self._seen, "slots": [dataclasses.asdict(x) for x in self._slots]}),
                                  encoding="utf-8")
        except OSError:
            pass

    def fill(self, s: PrinterState, now: str | None = None) -> PrinterState:
        if s.online:
            if s.canvas:
                changed = list(s.canvas) != self._slots
                self._slots, self._seen = list(s.canvas), now or datetime.now().isoformat(timespec="seconds")
                if changed:
                    self._save()
            return s
        if not self._slots:
            return s
        if self._seen is not None:
            self._save()  # remember when it was last seen, across a restart
        return dataclasses.replace(s, canvas=list(self._slots), canvas_seen=self._seen)
