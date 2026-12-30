"""Maintenance reminders: routine jobs counted in printer hours (time spent printing), pushed once when due."""

from __future__ import annotations

import logging
from datetime import date
from typing import Awaitable, Callable

from ..events import Event
from .costs import _hours

log = logging.getLogger(__name__)

BUILTINS = (("Clean nozzle and wiper", 50), ("Clean build plate (deep wash)", 50), ("Lubricate rods and lead screws", 100),
            ("Check belt tension", 200), ("Inspect PTFE tube and filament cutter", 200), ("Clean chamber and fan filters", 300))
_EDITABLE = {"name", "interval_h"}


def _name(v) -> str:
    if not isinstance(v, str) or not 1 <= len(v.strip()) <= 60:
        raise ValueError("the name must be 1 to 60 characters")
    return v.strip()


def _interval(v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 1 <= v <= 10000:
        raise ValueError("the interval must be 1 to 10000 hours")
    return float(v)


class Maintenance:
    def __init__(self, db, notify: Callable[[Event], Awaitable[None]]) -> None:
        self.db = db
        self.notify = notify
        if self.db.execute("select 1 from maintenance where builtin=1 limit 1").fetchone() is None:
            now = self.hours()
            for name, interval in BUILTINS:
                self.db.execute("insert into maintenance (name, interval_h, done_at_h, done_on, builtin) values (?,?,?,?,1)",
                                (name, interval, now, ""))

    def hours(self) -> float:
        return round(sum(_hours(s, e) for s, e in self.db.execute("select started, ended from prints where ended is not null")), 2)

    def _row(self, r, now: float) -> dict:
        since = round(max(0.0, now - r[3]), 1)
        return {"id": r[0], "name": r[1], "interval_h": r[2], "since_h": since, "due": since >= r[2], "done_on": r[4],
                "builtin": bool(r[5])}

    def _rows(self):
        return self.db.execute("select id, name, interval_h, done_at_h, done_on, builtin, notified from maintenance order by id").fetchall()

    def list(self) -> list[dict]:
        now = self.hours()
        return [self._row(r, now) for r in self._rows()]

    def get(self, tid: int) -> dict:
        r = self.db.execute("select id, name, interval_h, done_at_h, done_on, builtin, notified from maintenance where id=?",
                            (tid,)).fetchone()
        if r is None:
            raise KeyError(tid)
        return self._row(r, self.hours())

    def add(self, name, interval_h) -> dict:
        cur = self.db.execute("insert into maintenance (name, interval_h, done_at_h, done_on, builtin) values (?,?,?,?,0)",
                              (_name(name), _interval(interval_h), self.hours(), date.today().isoformat()))
        return self.get(cur.lastrowid)

    def update(self, tid: int, **changes) -> dict:
        bad = set(changes) - _EDITABLE
        if bad:
            raise ValueError(f"cannot change: {', '.join(sorted(bad))}")
        self.get(tid)
        if "name" in changes:
            self.db.execute("update maintenance set name=? where id=?", (_name(changes["name"]), tid))
        if "interval_h" in changes:
            self.db.execute("update maintenance set interval_h=?, notified=0 where id=?", (_interval(changes["interval_h"]), tid))
        return self.get(tid)

    def delete(self, tid: int) -> None:
        if self.get(tid)["builtin"]:
            raise PermissionError("built-in tasks can't be deleted; change their interval instead")
        self.db.execute("delete from maintenance where id=?", (tid,))

    def done(self, tid: int) -> dict:
        self.get(tid)
        self.db.execute("update maintenance set done_at_h=?, done_on=?, notified=0 where id=?",
                        (self.hours(), date.today().isoformat(), tid))
        return self.get(tid)

    def export(self) -> list[dict]:
        return [{k: t[k] for k in ("name", "interval_h", "since_h", "done_on", "builtin")} for t in self.list()]

    def restore(self, items: list) -> tuple[int, list[str]]:
        """Built-in tasks are matched by name and take the file's interval; own tasks are added unless one has the
        same name. Hours since done carry over, so a task due before the backup is still due. A bad entry is
        skipped on its own (returned as a problem); a task already pushed as due isn't pushed again."""
        now, n, problems = self.hours(), 0, []
        rows = {(bool(r[5]), r[1]): r[0] for r in self._rows()}
        for e in items if isinstance(items, list) else []:
            try:
                if not isinstance(e, dict):
                    raise ValueError("entry is not an object")
                name, interval = _name(e.get("name")), _interval(e.get("interval_h"))
                since = e.get("since_h") or 0
                if isinstance(since, bool) or not isinstance(since, (int, float)):
                    raise ValueError("since_h must be a number")
                since = max(0.0, float(since))
            except (ValueError, TypeError) as ex:
                problems.append(f"maintenance {e.get('name') if isinstance(e, dict) else '?'}: {ex}")
                continue
            done_on = str(e.get("done_on") or "")[:10]
            tid = rows.get((bool(e.get("builtin")), name))
            if tid is None and e.get("builtin"):
                continue  # a built-in this version doesn't have
            if tid is None:
                cur = self.db.execute("insert into maintenance (name, interval_h, done_at_h, done_on, builtin) values (?,?,?,?,0)",
                                      (name, interval, now - since, done_on))
                rows[(False, name)] = cur.lastrowid
            else:
                # keep "already pushed" while the task stays due, so a re-import doesn't push it again
                self.db.execute("update maintenance set interval_h=?, done_at_h=?, done_on=?, "
                                "notified=case when ? then notified else 0 end where id=?",
                                (interval, now - since, done_on, int(since >= interval), tid))
            n += 1
        return n, problems

    async def check(self) -> None:
        """Push once for tasks that became due since the last check."""
        now = self.hours()
        fresh = [r for r in self._rows() if not r[6] and self._row(r, now)["due"]]
        if not fresh:
            return
        for r in fresh:
            self.db.execute("update maintenance set notified=1 where id=?", (r[0],))
        try:
            await self.notify(Event("maintenance_due", "Maintenance due", ", ".join(r[1] for r in fresh), url="/#maintenance"))
        except Exception:  # noqa: BLE001 - a failed push must not break print-end handling
            log.warning("maintenance_due notify failed", exc_info=True)

    async def on_print_finished(self, row: dict) -> None:
        await self.check()
