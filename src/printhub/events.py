"""Printer state changes → notification events (pure; the app feeds every published state).

Kinds: started, first_layer_done, paused, runout, error, finished, bed_cooled, offline, spool_low, maintenance_due, scheduled_start.
Runout and error codes have not been captured yet: a pause whose reason code is in
RUNOUT_REASONS is "runout"; any other pause says "paused" and shows the code.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, replace
from typing import Callable

from .cc2.state import PrinterState, exception_name

ACTIVE = {"printing", "paused"}
KINDS = ("started", "first_layer_done", "paused", "runout", "error", "finished", "bed_cooled", "offline", "spool_low", "maintenance_due", "scheduled_start")
RUNOUT_REASONS: set[int] = set()  # fill in once a real runout has been captured
RUNOUT_ERROR = 109  # exception_status code, from the elegoo-link SDK table (not yet seen on this printer)
START_WAIT = 5
COMPLETED_SUB = 2077
OFFLINE_HOLD_S = 60  # Wi-Fi drops of a few seconds are common and harmless


@dataclass(frozen=True)
class Event:
    kind: str
    title: str
    body: str
    snapshot: bool = False  # attach a camera frame
    url: str | None = None  # where tapping the notification goes; None = the live page


def queue_note(event: Event, next_label: str | None) -> Event:
    """A finished push names the next queued job and opens the Printer tab, instead of a second push."""
    if event.kind != "finished" or not next_label:
        return event
    name = event.body.removesuffix(" is done")
    return replace(event, body=f"Done: {name}. Up next: {next_label} — clear the bed, then tap Start", url="/#printer")


def link_print(event: Event, pid: int | None) -> Event:
    """A finished print's notification opens that print in History (to rate it)."""
    if event.kind == "finished" and pid is not None:
        return replace(event, url=f"/#library/history/{pid}")
    return event


def diff_events(prev: PrinterState, cur: PrinterState) -> list[Event]:
    """Events between two online states."""
    if not (prev.online and cur.online):
        return []
    name = cur.filename or prev.filename or "The print"
    out: list[Event] = []
    new_errors = [c for c in cur.errors if c not in prev.errors]
    runout = RUNOUT_ERROR in new_errors
    if runout:
        new_errors.remove(RUNOUT_ERROR)
        out.append(Event("runout", "Filament ran out", f"{name}: load filament to resume", snapshot=True))
    if new_errors:
        out.append(Event("error", "Printer error", f"{', '.join(exception_name(c) for c in new_errors)} ({cur.state})",
                         snapshot=True))
    elif cur.state == "emergency stop" and prev.state != cur.state:
        out.append(Event("error", "Emergency stop", "The printer stopped", snapshot=True))
    if cur.state == "power loss recovery" and prev.state != cur.state:
        out.append(Event("error", "Recovering after power loss", f"{name}: the printer is restoring the print",
                         snapshot=True))
    if cur.state == "printing" and prev.state not in ACTIVE:
        out.append(Event("started", "Print started", name))
    if cur.state in ACTIVE and prev.layer == 1 and (cur.layer or 0) >= 2:
        out.append(Event("first_layer_done", "First layer done", f"{name}: check the first layer", snapshot=True))
    if prev.state == "printing" and cur.state == "paused" and not runout:
        if cur.reason_code in RUNOUT_REASONS:
            out.append(Event("runout", "Filament ran out", f"{name} is paused: load filament to resume",
                             snapshot=True))
        else:
            why = f" (reason {cur.reason_code})" if cur.reason_code else ""
            out.append(Event("paused", "Print paused", f"{name}{why}", snapshot=True))
    # sub_status 2077 is the CC2's "completed": it goes idle from there at 99%, never reaching 100.
    done = (prev.progress or 0) >= 100 or prev.sub_state == COMPLETED_SUB
    if prev.state in ACTIVE and (cur.state == "completed" or (cur.state == "idle" and done)):
        out.append(Event("finished", "Print finished", f"{name} is done", snapshot=True))
    return out


class EventWatcher:
    """Feeds diff_events with the last ONLINE state, so a reconnect compares against what was
    seen before the drop (no fake "started"), and adds offline and bed_cooled. Offline is held for OFFLINE_HOLD_S and
    dropped if the printer returns: no state arrives while it is away, so the caller calls tick() after wait()."""

    def __init__(self, bed_cool_c: float = 40.0, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._offline_since: float | None = None
        self.bed_cool_c = bed_cool_c
        self.last: PrinterState | None = None
        self._offline_sent = False
        self._cooling = False
        self._pending: tuple[Event, int] | None = None  # 'started' waiting for the file name

    def feed(self, s: PrinterState) -> list[Event]:
        if not s.online:
            if self.last and self.last.state in ACTIVE and not self._offline_sent and self._offline_since is None:
                self._offline_since = self.clock()
            return self.tick()
        was_away = self._offline_sent or self._offline_since is not None
        self._offline_sent = False
        self._offline_since = None
        if self.last is None:  # first state after startup is the baseline
            self.last = s
            return []
        out = diff_events(self.last, s)
        if was_away and not out and self.last.state in ACTIVE and s.state not in ACTIVE | {"completed", "cancelled"}:
            # a short power cut reboots the printer to idle: without this the lost print would go unnoticed
            out.append(Event("offline", "Printer is back, but not printing",
                             f"{self.last.filename or 'The print'} ended or was lost while the printer was out of reach"))
        self.last = s
        out = self._hold_start(out, s)
        kinds = {e.kind for e in out}
        if "started" in kinds:
            self._cooling = False
        if "finished" in kinds:
            self._cooling = True
        if self._cooling and s.bed_c is not None and s.bed_c < self.bed_cool_c and "finished" not in kinds:
            self._cooling = False
            out.append(Event("bed_cooled", "Bed cooled", f"Bed is {s.bed_c:.0f} °C: safe to take the print off"))
        return out

    def wait(self) -> float | None:
        """Seconds until tick() may have something to say; None = nothing is held."""
        if self._offline_since is None:
            return None
        return max(0.0, self._offline_since + OFFLINE_HOLD_S - self.clock())

    def tick(self) -> list[Event]:
        if self._offline_since is None or self.clock() - self._offline_since < OFFLINE_HOLD_S:
            return []
        self._offline_since, self._offline_sent = None, True
        return [Event("offline", "Printer offline", f"Lost the printer during {(self.last and self.last.filename) or 'a print'}")]

    def _hold_start(self, out: list[Event], s: PrinterState) -> list[Event]:
        """The CC2 reports "printing" one push before the file name: hold "started" until the
        name arrives (at most START_WAIT pushes) so the notification says what is printing."""
        for e in out:
            if e.kind == "started" and not s.filename:
                self._pending = (e, 0)
        out = [e for e in out if not (e.kind == "started" and self._pending and e is self._pending[0])]
        if self._pending:
            e, n = self._pending
            if s.filename or n + 1 >= START_WAIT or s.state not in ACTIVE:
                self._pending = None
                body = s.filename or e.body
                return [Event(e.kind, e.title, body, e.snapshot)] + out
            self._pending = (e, n + 1)
        return out
