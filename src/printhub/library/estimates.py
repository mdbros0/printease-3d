"""The slicer's print time per print, kept with the print so it can be compared with how long it really took.

It is stored when the print ends (a slice can be deleted later) and once at startup for prints from before this."""

from __future__ import annotations

import json
import logging
import math
import re
from collections.abc import Awaitable, Callable
from datetime import datetime
from statistics import median

log = logging.getLogger(__name__)

EXTRA_S = 600       # heating and bed levelling, until there are enough own prints to tell
EXTRA_FROM = 20     # the newest prints the real figure comes from
EXTRA_MIN = 5       # fewer than this say too little


def seconds(t) -> int | None:
    """The slicer's "1d 2h 3m 4s" (or a plain number) in seconds."""
    if isinstance(t, bool) or t is None:
        return None
    if isinstance(t, (int, float)):
        return int(t) if math.isfinite(t) else None
    parts = re.findall(r"(\d+)\s*([dhms])", str(t))
    return sum(int(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u] for n, u in parts) if parts else None


def _took(started: str, ended: str) -> float | None:
    try:
        s = (datetime.fromisoformat(ended) - datetime.fromisoformat(started)).total_seconds()
    except (TypeError, ValueError):
        return None
    return s if s > 0 else None


class Estimates:
    def __init__(self, db, detail: Callable[[str], Awaitable[dict | None]] | None = None) -> None:
        self.db = db
        self.detail = detail    # async filename -> printer file detail (1046), for files PrintEase 3D didn't slice

    def _store(self, print_id: int, secs: int | None) -> None:
        if secs and secs > 0:
            self.db.execute("insert or ignore into print_estimates (print_id, seconds) values (?,?)", (print_id, secs))

    def _of_slice(self, slice_id: str | None) -> int | None:
        r = self.db.execute("select stats_json from slices where id=?", (slice_id,)).fetchone() if slice_id else None
        return seconds(json.loads(r[0]).get("estimated_time")) if r and r[0] else None

    def backfill(self) -> None:
        for pid, sid in self.db.execute("select p.id, p.slice_id from prints p left join print_estimates e on e.print_id = p.id "
                                        "where e.print_id is null and p.slice_id is not null").fetchall():
            self._store(pid, self._of_slice(sid))

    async def on_print_finished(self, row: dict) -> None:
        secs = self._of_slice(row.get("slice_id"))
        if secs is None and self.detail is not None and row["result"] == "completed":
            try:
                secs = seconds((await self.detail(row["filename"]) or {}).get("print_time"))
            except Exception:  # noqa: BLE001 - no estimate is fine
                log.info("no print time for %s", row["filename"], exc_info=True)
        self._store(row["id"], secs)

    def of(self, print_id: int, slice_id: str | None = None) -> int | None:
        r = self.db.execute("select seconds from print_estimates where print_id=?", (print_id,)).fetchone()
        return r[0] if r else self._of_slice(slice_id)

    def _pairs(self, since: str = "", limit: int = -1) -> list[tuple[int, float]]:
        """(estimated, took) of completed prints with an estimate, newest first."""
        return [(est, took) for est, started, ended in self.db.execute(
            "select e.seconds, p.started, p.ended from prints p join print_estimates e on e.print_id = p.id "
            "where p.result = 'completed' and p.ended is not null and p.ended >= ? order by p.id desc limit ?", (since, limit))
            if (took := _took(started, ended)) is not None]

    def extra(self) -> dict:
        """How much longer than the slicer says a print usually takes: {seconds, prints}; prints is 0 for the default."""
        diffs = [took - est for est, took in self._pairs(limit=EXTRA_FROM)]
        if len(diffs) < EXTRA_MIN:
            return {"seconds": EXTRA_S, "prints": 0}
        return {"seconds": max(0, round(median(diffs))), "prints": len(diffs)}

    def compare(self, since: str) -> dict | None:
        """Completed prints ended since then that have an estimate: totals and the usual (median) difference, in seconds."""
        pairs = self._pairs(since)
        if not pairs:
            return None
        return {"prints": len(pairs), "estimated_s": sum(e for e, _ in pairs), "actual_s": round(sum(t for _, t in pairs)),
                "usual_diff_s": round(median(t - e for e, t in pairs))}
