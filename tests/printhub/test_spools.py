import asyncio
import functools

import pytest

from printhub.db import open_db
from printhub.library.spools import LOW_G, Spools, grams_by_tray
from printhub.cc2.state import Slot


def sync(fn):
    @functools.wraps(fn)
    def w(*a, **k):
        return asyncio.run(fn(*a, **k))
    return w


class Env:
    def __init__(self, tmp_path, slice_row=None, detail=None):
        self.db = open_db(tmp_path / "s.db")
        self.events = []
        self.slice_row, self.detail = slice_row, detail

        async def notify(e):
            self.events.append(e)

        async def det(name):
            return self.detail

        self.sp = Spools(self.db, notify, slice_of=lambda row: self.slice_row, detail=det)

    def print_row(self, **kw):
        row = {"filename": "a.gcode", "slice_id": "s1", "result": "completed", "progress": 100, "slot_map": [],
               "trays_seen": [], "used_g": 0.0, "grams": {"used_g": 0.0}, "deduction": "none"}
        row.update(kw)
        cur = self.db.execute("insert into prints (printer_filename, started, result, deduction) values (?,?,?,?)",
                              (row["filename"], "t", row["result"], "none"))
        row["id"] = cur.lastrowid
        return row

    def remaining(self, spool):
        return self.sp.get(spool["id"])["remaining_g"]

    def deduction(self, row):
        return self.db.execute("select deduction, grams_json from prints where id=?", (row["id"],)).fetchone()


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def two(env, g=500):
    a = env.sp.create("A", "PLA", "#FFFFFF", 1000, g)
    b = env.sp.create("B", "PLA", "#000000", 1000, g)
    return env.sp.assign(a["id"], 2), env.sp.assign(b["id"], 0)


MAP = [{"t": 0, "canvas_id": 0, "tray_id": 2}, {"t": 1, "canvas_id": 0, "tray_id": 0}]


@sync
async def test_deduct_from_slice_per_tool(env):
    a, b = two(env)
    env.slice_row = {"stats": {"filament_g_per_tool": [10, 5]}}
    await env.sp.on_print_finished(env.print_row(slot_map=MAP))
    assert env.remaining(a) == 490 and env.remaining(b) == 495


@sync
async def test_cancelled_prorated(env):
    a, b = two(env)
    env.slice_row = {"stats": {"filament_g_per_tool": [10, 5]}}
    row = env.print_row(slot_map=MAP, result="cancelled", progress=40)
    await env.sp.on_print_finished(row)
    assert env.remaining(a) == 496 and env.remaining(b) == 498
    assert env.deduction(row)[0] == "done"


@sync
async def test_external_single_colour_single_tray(env):
    a, b = two(env)
    env.slice_row = None
    env.detail = {"total_filament_used": 12.5, "color_map": [{"t": 0, "color": "#FFF"}]}
    await env.sp.on_print_finished(env.print_row(trays_seen=[2]))
    assert env.remaining(a) == 487.5 and env.remaining(b) == 500


@sync
async def test_external_multicolour_needs_confirm(env):
    a, b = two(env)
    env.detail = {"total_filament_used": 15, "color_map": [{"t": 0}, {"t": 1}]}
    row = env.print_row(trays_seen=[2, 0])
    await env.sp.on_print_finished(row)
    assert env.deduction(row)[0] == "needs_confirm"
    assert env.remaining(a) == 500 and env.remaining(b) == 500


@sync
async def test_low_spool_pushes_once(env):
    a = env.sp.assign(env.sp.create("A", "PLA", "#FFFFFF", 1000, 160)["id"], 2)
    env.slice_row = {"stats": {"filament_g_per_tool": [20]}}
    m = [{"t": 0, "canvas_id": 0, "tray_id": 2}]
    await env.sp.on_print_finished(env.print_row(slot_map=m))
    assert [(e.kind, e.body) for e in env.events] == [("spool_low", "A in slot 3: 140 g left")]
    await env.sp.on_print_finished(env.print_row(slot_map=m))
    assert len(env.events) == 1 and env.remaining(a) == 120 and LOW_G == 150


def test_assign_moves_spool_off_tray(env):
    a = env.sp.create("A", "PLA", "#FFFFFF", 1000)
    b = env.sp.create("B", "PLA", "#000000", 1000)
    env.sp.assign(a["id"], 1)
    env.sp.assign(b["id"], 1)
    assert env.sp.get(a["id"])["tray_id"] is None and env.sp.get(b["id"])["tray_id"] == 1
    assert env.sp.assign(b["id"], None)["tray_id"] is None


def test_slot_mismatch(env):
    a = env.sp.create("A", "PETG", "#FFFFFF", 1000)
    b = env.sp.create("B", "PLA", "#202020", 1000)
    c = env.sp.create("C", "PLA", "#FFFFFF", 1000)
    for s, t in ((a, 0), (b, 1), (c, 2)):
        env.sp.assign(s["id"], t)
    canvas = [Slot(0, 0, "PLA", "PLA", "#FFFFFF", 1), Slot(0, 1, "PLA", "PLA", "#000000", 1),
              Slot(0, 2, "PLA", "PLA", "#FFFFFF", 1), Slot(0, 3, "PLA", "PLA", "#FF0000", 1)]
    st = env.sp.slot_status(canvas)
    assert [s["mismatch"] for s in st] == [True, False, False, False]
    assert st[3]["spool"] is None and st[2]["spool"]["name"] == "C"


def test_import_refused_when_spools_exist(env):
    rows = [{"name": "A", "material": "PLA", "colour": "#fff000", "start_g": 1000, "remaining_g": 700, "tray_id": 1}]
    assert env.sp.import_rows(rows) == 1
    assert env.sp.list()[0]["remaining_g"] == 700 and env.sp.list()[0]["tray_id"] == 1
    with pytest.raises(ValueError):
        env.sp.import_rows(rows)


def test_grams_by_tray_unknown_is_uncertain():
    assert grams_by_tray({"result": "completed", "slot_map": [], "trays_seen": [1, 2]}, None, None) == (None, None)


def test_import_is_all_or_nothing(env):
    good = {"name": "A", "material": "PLA", "colour": "#FFFFFF", "start_g": 1000}
    for bad in ({**good, "remaining_g": -5}, {**good, "tray_id": "x"}, {**good, "colour": "red"},
                {"name": "B"}):
        with pytest.raises(ValueError):
            env.sp.import_rows([good, good, bad])
        assert env.sp.list(include_archived=True) == []


@sync
async def test_second_call_does_not_double_deduct(env):
    a, b = two(env)
    env.slice_row = {"stats": {"filament_g_per_tool": [10, 5]}}
    row = env.print_row(slot_map=MAP)
    await env.sp.on_print_finished(row)
    await env.sp.on_print_finished(row)  # stale dict still says 'none'
    assert env.remaining(a) == 490


def test_measured_used_g_not_prorated():
    row = {"result": "cancelled", "progress": 40, "slot_map": [], "trays_seen": [1], "used_g": 10.0}
    assert grams_by_tray(row, None, None) == (None, {1: 10.0})


def test_measured_used_g_not_prorated_with_detail():
    row = {"result": "cancelled", "progress": 40, "slot_map": [], "trays_seen": [1], "used_g": 10.0}
    assert grams_by_tray(row, None, {"color_map": [{"t": 0}]}) == ({1: 10.0}, None)


def test_import_rejects_duplicate_tray_ids(env):
    a = {"name": "A", "material": "PLA", "colour": "#FFFFFF", "start_g": 1000, "tray_id": 1}
    with pytest.raises(ValueError):
        env.sp.import_rows([a, {**a, "name": "B"}])
    assert env.sp.list(include_archived=True) == []
