import asyncio
import functools
import json
from dataclasses import replace

import pytest

from printhub.db import open_db
from printhub.events import Event
from printhub.library.history import HistoryRecorder, used_grams
from printhub.library.store import Library

from fakes import IDLE, PRINTING


def sync(fn):
    @functools.wraps(fn)
    def w(*a, **k):
        return asyncio.run(fn(*a, **k))
    return w


def P(progress=10, mm=None, filename="a.gcode", state="printing", **kw):
    return replace(PRINTING, filename=filename, progress=progress, extruder_mm=mm, state=state, **kw)


@pytest.fixture
def rec(tmp_path):
    db = open_db(tmp_path / "h.db")
    lib = Library(db, tmp_path / "library")
    return HistoryRecorder(db, lib, tmp_path)


def rows(rec):
    return rec.db.execute("select id, slice_id, printer_filename, ended, result, progress, slot_map_json, "
                          "trays_seen_json, used_mm, snapshots_json from prints order by id").fetchall()


@sync
async def test_records_a_completed_print(rec):
    done = []

    async def cb(row):
        done.append(row)

    rec.on_finished.append(cb)
    await rec.feed(IDLE)
    await rec.feed(P(10, 100))
    assert rec.current()["filename"] == "a.gcode"
    await rec.feed(P(100, 600))
    await rec.feed(IDLE)
    (r,) = rows(rec)
    assert r[4] == "completed" and r[8] == 500 and json.loads(r[7]) == [3] and r[3]
    assert rec.current() is None
    assert len(done) == 1 and done[0]["result"] == "completed" and done[0]["used_mm"] == 500


@sync
async def test_idle_at_100_after_last_seen_99_is_completed(rec):
    await rec.feed(P(10, 0))
    await rec.feed(P(99, 5))
    await rec.feed(replace(IDLE, state="idle", progress=100))
    (r,) = rows(rec)
    assert r[4] == "completed"


@sync
async def test_last_layer_reached_then_idle_with_progress_0_is_completed(rec):
    """A timelapse print goes to 'composing the video' with progress 0 and no state: the Benchy (240 of 240 layers) was recorded as cancelled."""
    await rec.feed(P(10, 0, layer=10, total_layers=240))
    await rec.feed(P(99, 5, layer=240, total_layers=240))
    await rec.feed(replace(IDLE, state="idle", progress=0))
    (r,) = rows(rec)
    assert r[4] == "completed"


@sync
async def test_completed_code_2077_then_idle_at_0_is_completed(rec):
    """Dec 10: the PS5 stand printed fully; the printer said 2077 at 99% then dropped to idle at 0%."""
    await rec.feed(P(10, 0, layer=10, total_layers=240))
    await rec.feed(P(99, 5, layer=230, total_layers=240, sub_state=2077))
    await rec.feed(replace(IDLE, state="idle", progress=0))
    (r,) = rows(rec)
    assert r[4] == "completed"


@sync
async def test_stopped_before_the_last_layer_stays_cancelled(rec):
    await rec.feed(P(10, 0, layer=10, total_layers=240))
    await rec.feed(P(97, 5, layer=230, total_layers=240))
    await rec.feed(replace(IDLE, state="idle", progress=0))
    (r,) = rows(rec)
    assert r[4] == "cancelled"


@sync
async def test_idle_below_100_is_cancelled(rec):
    await rec.feed(P(10, 0))
    await rec.feed(P(60, 5))
    await rec.feed(replace(IDLE, state="idle", progress=0))
    (r,) = rows(rec)
    assert r[4] == "cancelled"


@sync
async def test_cancelled_print(rec):
    await rec.feed(P(10, 0))
    await rec.feed(P(40, 5))
    await rec.feed(replace(IDLE, state="cancelled", progress=40))
    (r,) = rows(rec)
    assert r[4] == "cancelled" and r[5] == 40


@sync
async def test_links_slice_and_slot_map(rec):
    name = "Box p1 abc123.gcode"
    s = rec.library.create_slice("m1", 1, {})
    rec.library.update_slice(s["id"], printer_filename=name)
    sm = [{"t": 0, "canvas_id": 0, "tray_id": 2}]
    rec.note_start(name, sm)
    await rec.feed(P(1, 0, filename=name))
    (r,) = rows(rec)
    assert r[1] == s["id"] and json.loads(r[6]) == sm
    # a different file does not pick up the remembered map
    await rec.feed(IDLE)
    await rec.feed(P(1, 0, filename="other.gcode"))
    assert rows(rec)[1][6] is None


@sync
async def test_offline_does_not_close(rec):
    await rec.feed(P(10, 0))
    await rec.feed(replace(IDLE, online=False, state="offline"))
    assert rows(rec)[0][3] is None and rec.current() is not None
    await rec.feed(P(20, 3))
    assert len(rows(rec)) == 1


@sync
async def test_restart_closes_stale_row(rec, tmp_path):
    await rec.feed(P(10, 0))
    again = HistoryRecorder(rec.db, rec.library, tmp_path)
    await again.feed(IDLE)
    assert rows(rec)[0][4] == "unknown" and rows(rec)[0][3]
    # same file still printing after a restart: continue
    await again.feed(P(10, 0))
    again2 = HistoryRecorder(rec.db, rec.library, tmp_path)
    await again2.feed(P(30, 50))
    assert len(rows(rec)) == 2 and rows(rec)[1][3] is None
    assert again2.current()["filename"] == "a.gcode"


@sync
async def test_retract_and_reset_not_counted(rec):
    for mm in (100, 98, 105, 0, 3):
        await rec.feed(P(10, mm))
    assert rows(rec)[0][8] == pytest.approx(10)
    await rec.feed(P(10, 5000))  # huge jump
    assert rows(rec)[0][8] == pytest.approx(10)


@sync
async def test_snapshots_saved(rec, tmp_path):
    await rec.feed(P(10, 0))
    await rec.on_event(Event("first_layer_done", "t", "b", True), b"jpg")
    await rec.feed(P(100, 10))
    await rec.feed(IDLE)
    await rec.on_event(Event("finished", "t", "b", True), b"jpg2")
    r = rows(rec)[0]
    assert (tmp_path / "history" / f"{r[0]}-finished.jpg").read_bytes() == b"jpg2"
    assert set(json.loads(r[9])) == {"first_layer_done", "finished"}
    await rec.on_event(Event("paused", "t", "b", True), b"x")  # not a history kind
    assert set(json.loads(rows(rec)[0][9])) == {"first_layer_done", "finished"}


def test_used_grams():
    assert used_grams(0) == 0
    assert 2.9 < used_grams(1000) < 3.1


@sync
async def test_filename_change_mid_print_makes_two_rows(rec):
    done = []

    async def cb(row):
        done.append(row)

    rec.on_finished.append(cb)
    await rec.feed(P(50, 0, filename="a.gcode"))
    await rec.feed(P(5, 0, filename="b.gcode"))
    r = rows(rec)
    assert [x[2] for x in r] == ["a.gcode", "b.gcode"]
    assert r[0][4] == "unknown" and r[0][3] and r[1][3] is None
    assert rec.current()["filename"] == "b.gcode"
    assert done == []  # an unknown end never triggers the deduction
    await rec.feed(IDLE)
    assert [d["filename"] for d in done] == ["b.gcode"]


@sync
async def test_late_note_fills_open_row(rec):
    await rec.feed(P(1, 0, filename="n.gcode"))
    assert rows(rec)[0][6] is None
    sm = [{"t": 0, "canvas_id": 0, "tray_id": 1}]
    rec.note_start("n.gcode", sm)
    assert json.loads(rows(rec)[0][6]) == sm
    rec.forget_note()
    assert rec._note is None


@sync
async def test_unseen_end_asks_with_measured_grams_and_never_deducts(tmp_path):
    db = open_db(tmp_path / "h.db")
    rec = HistoryRecorder(db, Library(db, tmp_path / "library"), tmp_path)
    done = []

    async def cb(row):
        done.append(row)

    rec.on_finished.append(cb)
    await rec.feed(P(10, 0, active_tray=(0, 2)))
    await rec.feed(P(20, 500, active_tray=(0, 2)))
    await rec.feed(P(5, 0, filename="b.gcode"))  # filename change: a.gcode ended unseen
    row = rec.get(1)
    assert row["result"] == "unknown" and row["deduction"] == "needs_confirm"
    assert row["grams"]["suggested"] == {"2": round(used_grams(500), 2)}
    assert done == []


@sync
async def test_unseen_end_without_measured_grams_stays_none(rec):
    await rec.feed(P(10, 0))
    await rec.feed(P(5, 0, filename="b.gcode"))
    assert rec.get(1)["deduction"] == "none"
