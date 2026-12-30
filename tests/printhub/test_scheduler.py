import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from printhub.cc2.link import PrinterError
from printhub.library.scheduler import Scheduler

from fakes import IDLE, PRINTING

NOW = datetime(2030, 1, 1, 22, 0, tzinfo=timezone.utc)
PAYLOAD = {"filename": "chota.gcode", "slot_map": [{"t": 0, "canvas_id": 0, "tray_id": 1}], "timelapse": False, "bed_level": True}


class Link:
    def __init__(self, state=IDLE):
        self.state = state


class Gate:
    def __init__(self, error=None):
        self.calls, self.error = [], error

    async def run(self, action, params, source, request_id=None):
        self.calls.append((action, params, source))
        if self.error:
            raise self.error
        return {"ok": True}


class History:
    def __init__(self):
        self.noted, self.forgot = [], 0

    def note_start(self, fn, sm):
        self.noted.append(fn)

    def forget_note(self):
        self.forgot += 1


class Pushes:
    def __init__(self):
        self.events = []

    async def __call__(self, e):
        self.events.append(e)


@pytest.fixture
def db(tmp_path):
    from printhub.db import open_db
    return open_db(tmp_path / "t.db")


def make(db, state=IDLE, error=None):
    link, gate, hist, push = Link(state), Gate(error), History(), Pushes()
    return Scheduler(db, link, gate, hist, push), link, gate, hist, push


def run(coro):
    return asyncio.run(coro)


def test_schedule_rules(db):
    s, link, *_ = make(db)
    with pytest.raises(ValueError, match="bed"):
        s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=2), bed_clear=False, now=NOW)
    with pytest.raises(ValueError, match="24 hours"):
        s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=25), bed_clear=True, now=NOW)
    with pytest.raises(ValueError, match="already passed"):
        s.schedule(PAYLOAD, start_at=NOW - timedelta(minutes=1), bed_clear=True, now=NOW)
    with pytest.raises(ValueError, match=r"too soon.*2h 10m.*Start now"):  # 2 h print + 10 min heating from now
        s.schedule(PAYLOAD, finish_at=NOW + timedelta(hours=1), duration_s=7200, bed_clear=True, now=NOW)
    with pytest.raises(ValueError, match="filename"):
        s.schedule({"slot_map": []}, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    job = s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=2), bed_clear=True, now=NOW)
    assert job["state"] == "waiting" and job["finish_at"] is None
    with pytest.raises(PermissionError, match="already"):
        s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=3), bed_clear=True, now=NOW)
    s.cancel(job["id"])
    assert s.get(job["id"])["state"] == "cancelled"
    link.state = PRINTING
    with pytest.raises(PermissionError, match="idle"):
        s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=2), bed_clear=True, now=NOW)


def test_finish_by_works_back_from_the_print_time(db):
    s, *_ = make(db)
    job = s.schedule(PAYLOAD, finish_at=NOW + timedelta(hours=10), duration_s=4 * 3600, bed_clear=True, now=NOW)
    start = datetime.fromisoformat(job["start_at"])
    assert start == NOW + timedelta(hours=10) - timedelta(hours=4) - timedelta(minutes=10)
    with pytest.raises(ValueError, match="print time"):
        s.schedule(PAYLOAD, finish_at=NOW + timedelta(hours=10), bed_clear=True, now=NOW)


def test_reminds_once_then_starts_through_the_gate(db):
    s, link, gate, hist, push = make(db)
    job = s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    run(s.tick(NOW + timedelta(minutes=49)))
    assert not push.events and not gate.calls
    run(s.tick(NOW + timedelta(minutes=51)))
    run(s.tick(NOW + timedelta(minutes=52)))
    assert len(push.events) == 1 and push.events[0].kind == "scheduled_start" and "tap to cancel" in push.events[0].body
    run(s.tick(NOW + timedelta(hours=1, seconds=5)))
    assert gate.calls == [("start", {**PAYLOAD, "scheduled_id": job["id"]}, "app")]
    assert hist.noted == ["chota.gcode"] and s.get(job["id"])["state"] == "started"


def test_a_print_since_scheduling_fails_it(db):
    s, link, gate, hist, push = make(db)
    job = s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    db.execute("insert into prints (printer_filename, started, ended, result) values ('x.gcode', ?, ?, 'completed')",
               (datetime.now().isoformat(timespec="seconds"), datetime.now().isoformat(timespec="seconds")))
    run(s.tick(NOW + timedelta(hours=1)))
    got = s.get(job["id"])
    assert got["state"] == "failed" and "print ran" in got["reason"] and not gate.calls
    assert push.events[-1].title == "Scheduled print didn't start"


def test_printing_at_due_time_fails_at_once(db):
    s, link, gate, *_ = make(db)
    job = s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    link.state = replace(PRINTING)
    run(s.tick(NOW + timedelta(hours=1)))
    assert s.get(job["id"])["state"] == "failed" and not gate.calls


def test_offline_retries_until_thirty_minutes_late(db):
    s, link, gate, *_ = make(db)
    job = s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    link.state = replace(IDLE, online=False)
    run(s.tick(NOW + timedelta(hours=1, minutes=20)))
    assert s.get(job["id"])["state"] == "waiting"
    link.state = IDLE
    run(s.tick(NOW + timedelta(hours=1, minutes=25)))
    assert s.get(job["id"])["state"] == "started"
    job2 = s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=2), bed_clear=True, now=NOW)
    link.state = replace(IDLE, online=False)
    run(s.tick(NOW + timedelta(hours=2, minutes=31)))
    assert s.get(job2["id"])["state"] == "failed" and "offline" in s.get(job2["id"])["reason"]


def test_a_refused_start_fails_with_the_reason(db):
    s, link, gate, hist, push = make(db, error=PrinterError("printer error 1004"))
    job = s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    run(s.tick(NOW + timedelta(hours=1)))
    got = s.get(job["id"])
    assert got["state"] == "failed" and "1004" in got["reason"] and hist.forgot == 1


def test_a_job_long_past_its_time_never_starts(db):
    # PrintEase 3D (or the PC) was down at the start time and came back hours later
    s, link, gate, hist, push = make(db)
    job = s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    run(s.tick(NOW + timedelta(hours=8)))
    got = s.get(job["id"])
    assert got["state"] == "failed" and "wasn't running" in got["reason"] and not gate.calls


def test_cancel_during_the_start_wins_no_overwrite(db):
    class SlowGate(Gate):
        async def run(self, action, params, source, request_id=None):
            with pytest.raises(PermissionError):   # the job is claimed: cancel is refused, not silently lost
                sched.cancel(job["id"])
            return await super().run(action, params, source)
    sched, link, _, hist, push = make(db)
    sched.gate = SlowGate()
    job = sched.schedule(PAYLOAD, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    run(sched.tick(NOW + timedelta(hours=1)))
    assert sched.get(job["id"])["state"] == "started"


def test_a_start_timeout_keeps_the_note_and_says_check_the_printer(db):
    from printhub.cc2.link import PrinterTimeout
    s, link, gate, hist, push = make(db, error=PrinterTimeout("no reply"))
    job = s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    run(s.tick(NOW + timedelta(hours=1)))
    assert s.get(job["id"])["state"] == "started" and hist.forgot == 0
    assert "may have started" in push.events[-1].title


def test_a_print_since_scheduling_is_found_by_id_not_clock(db):
    s, link, gate, *_ = make(db)
    job = s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    # a print whose start time sorts before "created" (clock change) still counts
    db.execute("insert into prints (printer_filename, started, ended, result) values ('x.gcode', '2000-01-01T00:00:00', '2000-01-01T01:00:00', 'completed')")
    run(s.tick(NOW + timedelta(hours=1)))
    assert s.get(job["id"])["state"] == "failed" and not gate.calls


def test_out_of_date_printer_status_retries_instead_of_failing(db):
    from printhub.safety import SafetyError
    s, link, gate, hist, push = make(db, error=SafetyError("no news from the printer for 40 s", "telemetry_stale"))
    job = s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    run(s.tick(NOW + timedelta(hours=1)))
    got = s.get(job["id"])
    assert got["state"] == "waiting" and hist.forgot == 1      # put back, History's note dropped
    gate.error = None
    run(s.tick(NOW + timedelta(hours=1, minutes=1)))
    assert s.get(job["id"])["state"] == "started" and len(gate.calls) == 2


def test_a_scheduled_queue_job_leaves_up_next_only_when_it_starts(db):
    s, link, gate, hist, push = make(db)
    qid = db.execute("insert into queue (position, filename, slot_map_json, label, added) values (1,'chota.gcode','[]','chota','x')").lastrowid
    job = s.schedule({**PAYLOAD, "queue_id": qid}, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    assert db.execute("select 1 from queue where id=?", (qid,)).fetchone()          # still in Up next while waiting
    run(s.tick(NOW + timedelta(hours=1)))
    assert gate.calls[0][1] == {**PAYLOAD, "scheduled_id": job["id"]}               # queue_id never reaches the printer
    assert db.execute("select 1 from queue where id=?", (qid,)).fetchone() is None   # gone once it started


# Print later with the printer off (Dec 19): the slice is kept and sent only when it is time to print
LATER = {"slice_id": "s1", "name": "Miles Morales", "slot_map": [{"t": 0, "canvas_id": 0, "tray_id": 1}],
         "timelapse": True, "bed_level": True}


class Uploader:
    def __init__(self, error=None):
        self.calls, self.error = [], error

    async def __call__(self, slice_id):
        self.calls.append(slice_id)
        if self.error:
            raise self.error
        return "Miles_p1_s1.gcode"


def make_later(db, state=IDLE, upload_error=None):
    s, link, gate, hist, push = make(db, state)
    s.upload = Uploader(upload_error)
    return s, link, gate, hist, push, s.upload


def test_a_slice_can_be_scheduled_while_the_printer_is_offline(db):
    s, link, gate, hist, push, up = make_later(db, replace(IDLE, online=False))
    job = s.schedule(LATER, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    assert job["state"] == "waiting" and not up.calls  # nothing is sent yet
    # a file already on the printer still needs the printer there to schedule
    s.cancel(job["id"])
    with pytest.raises(PermissionError):
        s.schedule(PAYLOAD, start_at=NOW + timedelta(hours=2), bed_clear=True, now=NOW)


def test_a_busy_printer_still_refuses_a_scheduled_slice(db):
    s, *_ = make_later(db, PRINTING)
    with pytest.raises(PermissionError):
        s.schedule(LATER, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)


def test_the_slice_is_sent_at_the_start_time_then_started(db):
    s, link, gate, hist, push, up = make_later(db, replace(IDLE, online=False))
    job = s.schedule(LATER, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    run(s.tick(NOW + timedelta(minutes=55)))
    assert "Miles Morales starts at" in push.events[0].body
    run(s.tick(NOW + timedelta(hours=1, minutes=1)))  # still off: waits, sends nothing
    assert not up.calls and s.get(job["id"])["state"] == "waiting"
    link.state = IDLE
    run(s.tick(NOW + timedelta(hours=1, minutes=5)))
    assert up.calls == ["s1"]
    assert gate.calls == [("start", {"filename": "Miles_p1_s1.gcode", "slot_map": LATER["slot_map"], "timelapse": True,
                                     "bed_level": True, "scheduled_id": job["id"]}, "app")]
    assert hist.noted == ["Miles_p1_s1.gcode"] and s.get(job["id"])["state"] == "started"


def test_a_failed_send_fails_the_job_with_the_reason(db):
    s, link, gate, hist, push, up = make_later(db, upload_error=RuntimeError("the G-code of this slice is gone; slice it again"))
    job = s.schedule(LATER, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    run(s.tick(NOW + timedelta(hours=1)))
    got = s.get(job["id"])
    assert got["state"] == "failed" and "slice it again" in got["reason"] and not gate.calls
    assert push.events[-1].body.startswith("Miles Morales:")


@pytest.mark.parametrize("error", [None, RuntimeError("no")])
def test_starting_is_true_only_while_a_job_is_being_sent(db, error):
    """The job no longer waits and the printer still says idle, so this is what keeps the power on."""
    s, *_ = make_later(db)
    seen = []

    async def upload(_sid):
        seen.append((s.starting, s.waiting()))
        if error:
            raise error
        return "a.gcode"
    s.upload = upload
    s.schedule(LATER, start_at=NOW + timedelta(hours=1), bed_clear=True, now=NOW)
    asyncio.run(s.tick(NOW + timedelta(hours=1)))
    assert seen == [(True, None)] and s.starting is False
