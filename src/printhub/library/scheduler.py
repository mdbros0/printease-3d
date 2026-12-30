"""Start later / finish by: one print the user scheduled, having confirmed the bed is clear and will stay clear.

It starts by itself only if nothing printed since it was scheduled and the printer is idle when it is due: the bed he
confirmed must still be the bed. If a print ran or one is running at the due time, it fails at once. Only an offline
printer is retried, until 30 minutes past due. Every start goes through the safety Gate as the app would."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from ..cc2.link import PrinterTimeout
from ..safety import SafetyError

# gate refusals that clear up by themselves; the 30-minute limit still applies
RETRY_CODES = {"telemetry_stale", "printer_offline"}
from ..events import Event

log = logging.getLogger(__name__)

HEAT_UP = timedelta(minutes=10)
REMIND = timedelta(minutes=10)
GRACE = timedelta(minutes=30)
WINDOW = timedelta(hours=24)
TICK_S = 30


def _utc(v) -> datetime:
    d = datetime.fromisoformat(v) if isinstance(v, str) else v
    if not isinstance(d, datetime):
        raise ValueError("times must be ISO 8601")
    return (d if d.tzinfo else d.astimezone()).astimezone(timezone.utc)


def _mins(m: int) -> str:
    return (f"{m // 60}h" + (f" {m % 60}m" if m % 60 else "")) if m >= 60 else f"{m}m"


def _label(p: dict) -> str:
    return p.get("name") or p.get("filename") or "The print"


def _clock(d: datetime) -> str:
    return d.astimezone().strftime("%I:%M %p").lstrip("0")


class Scheduler:
    def __init__(self, db, link: Any, gate: Any, history: Any, notify: Callable[[Event], Awaitable[None]]) -> None:
        self.db, self.link, self.gate, self.history, self.notify = db, link, gate, history, notify
        self.starting = False  # a job was claimed and is being sent: it no longer waits, and the printer still says idle
        # sends a finished slice to the printer and returns its file name there (Print later sends at the start time)
        self.upload: Callable[[str], Awaitable[str]] | None = None
        # seconds a print usually takes on top of the slicer's time (heating, bed levelling)
        self.extra_s: Callable[[], float] = HEAT_UP.total_seconds

    def _row(self, r) -> dict:
        return {"id": r[0], "payload": json.loads(r[1]), "start_at": r[2], "finish_at": r[3], "state": r[4],
                "reason": r[5], "created": r[6], "reminded": bool(r[7])}

    def _q(self, where: str = "", args: tuple = ()):
        return self.db.execute("select id, payload_json, start_at, finish_at, state, reason, created, reminded from scheduled "
                               + where + " order by id desc", args).fetchall()

    def get(self, sid: int) -> dict:
        rows = self._q("where id=?", (sid,))
        if not rows:
            raise KeyError(sid)
        return self._row(rows[0])

    def list(self, limit: int = 5) -> list[dict]:
        return [self._row(r) for r in self._q()[:limit]]

    def waiting(self) -> dict | None:
        rows = self._q("where state='waiting'")
        return self._row(rows[0]) if rows else None

    def schedule(self, payload: dict, *, bed_clear: bool, start_at=None, finish_at=None, duration_s=None,
                 now: datetime | None = None) -> dict:
        if bed_clear is not True:
            raise ValueError("confirm the bed is clear and will stay clear until then")
        if not isinstance(payload, dict) or not isinstance(payload.get("slot_map"), list) or not (
                isinstance(payload.get("filename"), str) or isinstance(payload.get("slice_id"), str)):
            raise ValueError("the payload needs a filename or a slice_id, and a slot_map, as the start screen sends")
        # a slice is sent at the start time; a file already on the printer is started as it is
        keep = ("slice_id", "name") if isinstance(payload.get("slice_id"), str) else ("filename",)
        payload = {k: payload[k] for k in (*keep, "slot_map", "timelapse", "bed_level", "queue_id") if k in payload}
        if "queue_id" in payload and (isinstance(payload["queue_id"], bool) or not isinstance(payload["queue_id"], int)):
            raise ValueError("queue_id must be an Up next entry id")
        now = _utc(now or datetime.now(timezone.utc))
        if (start_at is None) == (finish_at is None):
            raise ValueError("give a start time or a finish time")
        finish = None
        if finish_at is not None:
            if isinstance(duration_s, bool) or not isinstance(duration_s, (int, float)) or duration_s <= 0:
                raise ValueError("finish by needs the print time of the file")
            finish = _utc(finish_at)
            run = timedelta(seconds=duration_s + self.extra_s())
            start = finish - run
        else:
            start = _utc(start_at)
        if start <= now:
            if finish is not None:
                need = int((finish - now).total_seconds() // 60) if finish > now else 0
                took = int(run.total_seconds() // 60)
                raise ValueError(f"that finish time is too soon: the print needs about {_mins(took)} including heating, "
                                 f"and there are only {_mins(need)} left. Pick a later finish time or use Start now")
            raise ValueError("that start time has already passed")
        if start > now + WINDOW:
            raise ValueError("the start must be within the next 24 hours")
        s = self.link.state
        # the printer may be off for a slice (nothing is sent until the start); if it is on it must be idle
        if (s.online and s.state != "idle") or (not s.online and "slice_id" not in payload):
            raise PermissionError("schedule while the printer is idle, with the bed as it will be")
        if self.waiting():
            raise PermissionError("a print is already scheduled; cancel it first")
        # the newest print now: any print with a higher id ran after this, whatever the clock said
        last = self.db.execute("select coalesce(max(id), 0) from prints").fetchone()[0]
        cur = self.db.execute(
            "insert into scheduled (payload_json, start_at, finish_at, state, reason, created, reminded, after_print) "
            "values (?,?,?,?,?,?,0,?)",
            (json.dumps(payload), start.isoformat(), finish.isoformat() if finish else None, "waiting", "",
             datetime.now(timezone.utc).isoformat(timespec="seconds"), last))
        return self.get(cur.lastrowid)

    def cancel(self, sid: int) -> dict:
        job = self.get(sid)
        # conditional, so a cancel can't overwrite a start the scheduler has already claimed
        if self.db.execute("update scheduled set state='cancelled' where id=? and state='waiting'", (sid,)).rowcount == 0:
            raise PermissionError(f"this print is {self.get(sid)['state']}, not waiting")
        return self.get(sid)

    async def _push(self, title: str, body: str) -> None:
        try:
            await self.notify(Event("scheduled_start", title, body, url="/#printer"))
        except Exception:  # noqa: BLE001 - a failed push must not stop the scheduler
            log.warning("scheduled_start notify failed", exc_info=True)

    async def _fail(self, job: dict, reason: str) -> None:
        self.db.execute("update scheduled set state='failed', reason=? where id=?", (reason, job["id"]))
        await self._push("Scheduled print didn't start", f"{_label(job['payload'])}: {reason}")

    async def tick(self, now: datetime | None = None) -> None:
        now = _utc(now or datetime.now(timezone.utc))
        job = self.waiting()
        if job is None:
            return
        start = _utc(job["start_at"])
        if not job["reminded"] and now >= start - REMIND and now < start:
            self.db.execute("update scheduled set reminded=1 where id=?", (job["id"],))
            await self._push("Print starts soon", f"{_label(job['payload'])} starts at {_clock(start)} — tap to cancel")
        if now < start:
            return
        after = self.db.execute("select after_print from scheduled where id=?", (job["id"],)).fetchone()[0]
        if self.db.execute("select 1 from prints where id > ?", (after,)).fetchone():
            await self._fail(job, "a print ran after it was scheduled, so the bed may not be clear")
            return
        s = self.link.state
        if now > start + GRACE:  # never start hours late (PC asleep, PrintEase 3D stopped, printer offline)
            reason = "the printer was offline" if not s.online else "PrintEase 3D wasn't running at the start time"
            await self._fail(job, reason)
            return
        if not s.online:
            return
        if s.state != "idle":
            await self._fail(job, f"the printer was {s.state} at the start time")
            return
        # claim the job first: a cancel arriving during the start is refused instead of silently lost
        if self.db.execute("update scheduled set state='started' where id=? and state='waiting'", (job["id"],)).rowcount == 0:
            return
        self.starting = True
        try:
            await self._start(job)
        finally:
            self.starting = False

    async def _start(self, job: dict) -> None:
        p = job["payload"]
        if "filename" not in p:  # Print later: the slice goes to the printer now
            try:
                if self.upload is None:
                    raise RuntimeError("PrintEase 3D can't send files from the scheduler")
                p = {"filename": await self.upload(p["slice_id"]),
                     **{k: v for k, v in p.items() if k not in ("slice_id", "name")}}
            except Exception as e:  # noqa: BLE001 - a send that fails ends this job, with its reason
                if not self.link.state.online:  # it dropped off while sending: try again next tick
                    self.db.execute("update scheduled set state='waiting' where id=? and state='started'", (job["id"],))
                    return
                await self._fail(job, getattr(e, "detail", None) or str(e) or type(e).__name__)
                return
        self.history.note_start(p["filename"], p["slot_map"])
        try:
            await self.gate.run("start", {**{k: v for k, v in p.items() if k != "queue_id"}, "scheduled_id": job["id"]}, "app")
            if "queue_id" in p:  # it came from Up next: it leaves the queue now that it has started
                self.db.execute("delete from queue where id=?", (p["queue_id"],))
        except PrinterTimeout:
            # the printer may well be printing: keep History's note and say so
            await self._push("Scheduled print may have started", f"{_label(p)}: the printer didn't answer — check it")
        except SafetyError as e:
            self.history.forget_note()
            if e.code in RETRY_CODES:  # the printer's status is briefly old or it just dropped off: try again next tick
                self.db.execute("update scheduled set state='waiting' where id=? and state='started'", (job["id"],))
                return
            await self._fail(job, str(e) or type(e).__name__)
        except Exception as e:  # noqa: BLE001 - any other refusal ends this job, with its reason
            self.history.forget_note()
            await self._fail(job, str(e) or type(e).__name__)

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep checking
                log.warning("scheduler tick failed", exc_info=True)
            await asyncio.sleep(TICK_S)
