"""When the printer's plug may be switched off, and what the printer is doing. The one place these are decided: the app's
power button and the Home Assistant bridge both use them, so the plug is never judged by two different rules."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .cc2.state import PrinterState

COOL_C = 50
DUE = timedelta(minutes=60)
FRESH_S = 15.0  # the printer answers a PING every 10 s; after this long its last state can't be trusted
HOLD_S = 60.0  # after sending a file or a start, until the printer reports it
RESTING = {"idle", "completed", "cancelled"}


def why_not_off(s: PrinterState, job: dict | None, now: datetime | None = None) -> str | None:
    """Why the power must stay on, or None when it is safe to cut. Anything unknown counts as not safe."""
    if not s.online:
        return "the printer is already off or offline"
    if s.state != "idle":
        return f"the printer is {s.state}; turn it off when it is idle"
    if s.nozzle_target or s.bed_target:
        return "the printer is heating; turn the heaters off first"
    if s.nozzle_target is None or s.bed_target is None:
        return "the heater state is unknown"
    if s.nozzle_c is None:
        return "the nozzle temperature is unknown"
    if s.nozzle_c >= COOL_C:
        return f"the nozzle is still {s.nozzle_c:.0f} °C; wait until it is under {COOL_C} °C"
    if job and datetime.fromisoformat(job["start_at"]) - (now or datetime.now(timezone.utc)) < DUE:
        p = job["payload"]
        return f"{p.get('name') or p.get('filename')} is scheduled to start soon; cancel it first"
    return None


class PowerHold:
    """Keeps the power on while a file or a start is being sent, and HOLD_S longer: the printer still says "idle" then."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._running, self._until = 0, float("-inf")

    def __enter__(self) -> None:
        self._running += 1

    def __exit__(self, *exc) -> None:
        self._running -= 1
        self._until = self.clock() + HOLD_S

    @property
    def active(self) -> bool:
        return self._running > 0 or self.clock() < self._until


def power_block(app_state: Any) -> str | None:
    """why_not_off for the running app, plus what the printer's own state can't tell: old news, or a print on its way."""
    link, s = app_state.link, app_state.link.state
    if s.online:
        age = link.heard_age()
        if age > FRESH_S:
            return f"no news from the printer for {age:.0f} s"
        if app_state.scheduler.starting or app_state.gate.hold.active:
            return "a print was just being sent or started; try again in a minute"
    return why_not_off(s, app_state.scheduler.waiting())


def is_busy(s: PrinterState) -> bool | None:
    """Working or heating; None while offline (the caller keeps what it knew before contact was lost)."""
    if not s.online:
        return None
    return s.state not in RESTING or bool(s.nozzle_target or s.bed_target)


def activity(s: PrinterState) -> str:
    """What the printer is doing right now, in words. Same wording as activity() in web/src/format.ts."""
    if not s.online:
        return "Offline"
    bed = bool(s.bed_target) and s.bed_c is not None and s.bed_c < s.bed_target - 3
    nozzle = bool(s.nozzle_target) and s.nozzle_c is not None and s.nozzle_c < s.nozzle_target - 5
    if s.state == "printing":
        if (s.layer or 0) <= 0:
            if s.sub_state == 2901:
                return "Auto leveling"
            if s.sub_state in (2801, 2802):
                return "Homing"
            if bed or s.sub_state == 1405:
                return "Heating bed"
            return "Heating nozzle" if nozzle else "Starting"
        return "Heating nozzle" if nozzle and s.nozzle_c < s.nozzle_target - 15 else "Printing"
    if s.state == "idle":
        if bed and nozzle:
            return "Heating nozzle & bed"
        return "Heating bed" if bed else "Heating nozzle" if nozzle else "Idle"
    return s.state[:1].upper() + s.state[1:]
