"""Telemetry history: temperatures, progress and layer every 30 s, kept for 24 h.

Read-only on the printer: it only consumes states the link already receives."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import time

from .cc2.state import PrinterState

log = logging.getLogger(__name__)

COLUMNS = ("nozzle", "nozzle_target", "bed", "bed_target", "chamber", "progress", "layer")
PRUNE_EVERY_S = 3600


class TelemetryRecorder:
    def __init__(self, db: sqlite3.Connection, every_s: float = 30.0, keep_h: float = 24.0) -> None:
        self.db, self.every_s, self.keep_h = db, every_s, keep_h
        self.active_every_s = min(every_s, 10.0)  # sample faster while a print is running
        self._last: float | None = None
        self._pruned: float | None = None

    def _interval(self, s: PrinterState) -> float:
        return self.active_every_s if s.state in ("printing", "paused") else self.every_s

    def sample(self, s: PrinterState, now: float) -> bool:
        if not s.online:
            return False
        if self._last is not None and now - self._last < self._interval(s):
            return False
        self._last = now
        self.db.execute(
            "insert or replace into telemetry (ts, nozzle, nozzle_target, bed, bed_target, chamber, progress, layer, state) "
            "values (?,?,?,?,?,?,?,?,?)",
            (int(now), s.nozzle_c, s.nozzle_target, s.bed_c, s.bed_target, s.chamber_c, s.progress, s.layer, s.state))
        if self._pruned is None or now - self._pruned >= PRUNE_EVERY_S:
            self._pruned = now
            self.db.execute("delete from telemetry where ts < ?", (int(now - self.keep_h * 3600),))
        return True

    async def run(self, link) -> None:
        """The link only publishes changed states, so also sample its current state on a timer."""
        q = link.subscribe()
        timed_out = False
        try:
            while True:
                if timed_out or self._last is None:
                    due = self._interval(link.state)  # never retry faster than the interval, stored or not
                else:
                    due = max(0.01, self._last + self._interval(link.state) - time.time())
                timed_out = False
                try:
                    state = await asyncio.wait_for(q.get(), due)
                except asyncio.TimeoutError:
                    state, timed_out = link.state, True
                try:
                    self.sample(state, time.time())
                except Exception:  # noqa: BLE001 - recording must never stop the loop
                    log.warning("could not record telemetry", exc_info=True)
        finally:
            link.unsubscribe(q)


def history(db: sqlite3.Connection, hours: float, now: float | None = None) -> dict:
    since = int((now if now is not None else time.time()) - hours * 3600)
    rows = db.execute(f"select ts, {', '.join(COLUMNS)} from telemetry where ts >= ? order by ts", (since,)).fetchall()
    out: dict = {"t": [r[0] for r in rows]}
    for i, c in enumerate(COLUMNS, start=1):
        out[c] = [r[i] for r in rows]
    return out
