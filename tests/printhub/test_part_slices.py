"""Settings of single parts on their way through a slice: request, saved setup, the file OrcaSlicer gets and the reuse key."""
import asyncio
import json
import shutil
from concurrent.futures import ThreadPoolExecutor

import pytest

from orcaslicer_mcp import orca
from printhub.db import open_db
from printhub.library import worker
from printhub.library.presets import validate_setup
from printhub.library.slicing import SliceRequest, ToolPlan
from printhub.library.store import Library
from printhub.library.threemf import read_3mf, read_model_file
from printhub.library.worker import SliceWorker, run_slice
from test_strip import conf
from test_worker import _box_stl
from threemf_build import Obj, Part, build_3mf

THEIRS = {"wall_loops": "5", "brim_type": "outer_only", "enable_support": "1", "outer_wall_speed": "300"}
KEPT = {"wall_loops": "5", "brim_type": "outer_only", "enable_support": "1"}


def pose(x, y): return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, 0, 1]


def two(path, settings=THEIRS, **kw):
    return build_3mf(path, [Obj(1, "Body", 1, [Part(2)], settings or {}), Obj(5, "Lid", 1, [Part(6, **kw)])], plates=[[1, 5]], filaments=["#FF0000"])


# ---------------------------------------------------------------- request and saved setup

def test_request_and_setup_fields():
    r = SliceRequest.from_json({})
    assert r.use_part_settings is True and r.part_settings == {}
    body = {"use_part_settings": False, "part_settings": {"1": {"wall_loops": 4, "brim_type": None}}}
    r = SliceRequest.from_json(body)
    assert r.use_part_settings is False and r.part_settings == body["part_settings"]
    assert validate_setup(body) == body
    for check in (SliceRequest.from_json, validate_setup):
        with pytest.raises(ValueError, match="use_part_settings"):
            check({"use_part_settings": "yes"})
        with pytest.raises(ValueError, match="can't be set for a single part"):
            check({"part_settings": {"1": {"speed_pct": 50}}})
        with pytest.raises(ValueError):
            check({"part_settings": {"1": {"wall_loops": 4000}}})


# ---------------------------------------------------------------- the file OrcaSlicer gets

def sliced(tmp_path, monkeypatch, src, body, preset_supports=True):
    """(settings per part in the 3MF handed to OrcaSlicer, how it was asked to slice)."""
    seen = []

    def fake(models, ids, *a, **kw):
        seen.append((models[0], kw))
        raise orca.OrcaError("stop here")
    monkeypatch.setattr(orca, "slice_multicolor", fake)
    monkeypatch.setattr(worker, "preset_values", lambda process: {"supports": preset_supports})
    req = SliceRequest.from_json({"plate": 1, "process": "P", "slots": {"1": 0}, **body})
    with pytest.raises(Exception, match="stop here"):
        run_slice(src, read_3mf(src) if src.suffix == ".3mf" else read_model_file(src), req, ToolPlan({1: 1}, [0], ["f"], ["#FF0000"], {1}, {}), tmp_path / "out")
    return conf(seen[0][0]), seen[0][1]


@pytest.mark.parametrize("body, body_part", [
    ({}, KEPT),
    ({"use_part_settings": False}, {}),
    ({"use_part_settings": False, "part_settings": {"1": {"wall_loops": 4}}}, {}),
    ({"part_settings": {"1": {"wall_loops": 9, "brim_type": None}}}, {"wall_loops": "9", "enable_support": "1"}),
    ({"overrides": {"supports": False}}, {"wall_loops": "5", "brim_type": "outer_only"}),
    ({"arrange": True}, KEPT),
])
def test_what_a_part_prints_with(tmp_path, monkeypatch, body, body_part):
    got, _ = sliced(tmp_path, monkeypatch, two(tmp_path / "t.3mf"), body)
    assert got["1"] == body_part and got["5"] == {}


def test_supports_off_in_the_preset_counts_unless_switched_on(tmp_path, monkeypatch):
    src = two(tmp_path / "t.3mf")
    assert "enable_support" not in sliced(tmp_path, monkeypatch, src, {}, preset_supports=False)[0]["1"]
    shutil.rmtree(tmp_path / "out")
    assert "enable_support" in sliced(tmp_path, monkeypatch, src, {"overrides": {"supports": True}}, preset_supports=False)[0]["1"]


def test_part_settings_stay_on_an_edited_plate_with_copies(tmp_path, monkeypatch):
    parts = [{"id": "1#0", "include": True, "transform": pose(40, 40)}, {"id": "1#1", "include": True, "transform": pose(90, 40)}, {"id": "5#0", "include": False}]
    got, _ = sliced(tmp_path, monkeypatch, two(tmp_path / "t.3mf"), {"parts": parts})
    assert got["1"] == KEPT


def test_a_slice_remembers_which_parts_printed_differently(tmp_path):
    src = build_3mf(tmp_path / "a.3mf", [Obj(1, "Body", 1, [Part(2)], {**THEIRS, "layer_height": "0.12"}),
                                        Obj(5, "Lid", 1, [Part(6), Part(7, subtype="modifier_part", settings={"wall_loops": "8"})])], plates=[[1, 5]], filaments=["#FF0000"])
    info = read_3mf(src)
    guest = two(tmp_path / "g.3mf", {"wall_loops": "7"})
    plate = {"wall_loops": 2, "brim_type": "no_brim", "supports": False, "layer_height": 0.12}

    def got(**body):
        req = SliceRequest.from_json(body)
        mid = "0123456789ab"
        req.added = {mid: worker.edits.AddedModel(guest, read_3mf(guest), "Guest")}
        return worker.printed_parts(src, info, req, worker.PartPlan(use=req.use_part_settings, edits=req.part_settings, supports=False), plate)
    # only what differs from the plate counts: not the same layer height, nor supports while the plate has none
    assert got() == [{"name": "Body", "values": {"wall_loops": 5, "brim_type": "outer_only"}, "areas": []},
                     {"name": "Lid", "values": {}, "areas": [{"name": "part7", "values": {"wall_loops": 8}}]}]
    assert got(use_part_settings=False) == []
    assert got(part_settings={"1": {"wall_loops": None, "brim_type": None}, "5": {"wall_loops": 3}})[0]["values"] == {"wall_loops": 3}
    left = got(parts=[{"id": "1#0", "include": False}, {"id": "5#0", "include": False}, {"id": "+0123456789ab#0", "include": True, "transform": pose(9, 9)}])
    assert [(p["name"], p["values"], p["areas"]) for p in left][0][0] == "Guest" and len(left) == 1


def test_an_stl_can_have_part_settings_and_is_still_arranged_and_turned(tmp_path, monkeypatch):
    stl = tmp_path / "box.stl"
    _box_stl(stl, 20, 20, 20)
    got, how = sliced(tmp_path, monkeypatch, stl, {"orient": True, "part_settings": {"1": {"wall_loops": 6}}})
    assert got == {"1": {"wall_loops": "6"}} and how["arrange"] is True and how["orient"] is True


# ---------------------------------------------------------------- the reuse key

def test_part_settings_are_in_the_reuse_key_only_where_they_matter(tmp_path):
    async def go():
        ex = ThreadPoolExecutor(1)
        lib = Library(open_db(tmp_path / "t.db"), tmp_path / "library", executor=ex)

        def runner(source, info, req, plan, outdir, report=None, **kw):
            outdir.mkdir(parents=True, exist_ok=True)
            (outdir / "a.gcode").write_text("G1 X1\n")
            return {"gcode": str(outdir / "a.gcode"), "filament_g_per_tool": [1.0], "tool_changes": 0, "layout_changed": False}
        w = SliceWorker(lib, lambda: [], runner)
        await w.start()

        async def one(m, **body):
            s = w.submit(m["id"], SliceRequest.from_json({"slots": {"1": 0}, **body}))
            while lib.get_slice(s["id"])["status"] != "done":
                await asyncio.sleep(0.01)
            return lib.get_slice(s["id"])

        async def before(m, *keys):
            """A slice as an earlier version would have stored it."""
            s = await one(m)
            old = {k: v for k, v in s["settings"].items() if k not in keys}
            lib.db.execute("update slices set settings_json=? where id=?", (json.dumps(old), s["id"]))
            return s["id"]
        try:
            own, _ = await lib.add(two(tmp_path / "a.3mf"), "own.3mf", "phone")
            plain, _ = await lib.add(two(tmp_path / "b.3mf", None), "plain.3mf", "phone")
            seam, _ = await lib.add(two(tmp_path / "c.3mf", None, extra_attrs={"paint_seam": "8"}), "seam.3mf", "phone")
            # settings of its own: an earlier slice printed without them, so it is not used again
            old = await before(own, "use_part_settings")
            on, off = await one(own), await one(own, use_part_settings=False)
            edit = await one(own, part_settings={"1": {"wall_loops": 9}})
            assert len({old, on["id"], off["id"], edit["id"]}) == 4
            assert on["settings"]["use_part_settings"] is True and off["settings"]["use_part_settings"] is False
            assert edit["settings"]["part_settings"] == {"1": {"wall_loops": 9}} and "part_settings" not in on["settings"]
            assert (await one(own))["id"] == on["id"]
            assert (await one(own, use_part_settings=False, part_settings={"1": {"wall_loops": 9}}))["id"] == off["id"]   # switched off: the edits don't count
            # nothing of its own: earlier slices are still used, whatever the switch says
            p = await before(plain)
            assert (await one(plain))["id"] == p == (await one(plain, use_part_settings=False))["id"]
            assert (await one(plain, part_settings={"5": {"wall_loops": 9}}))["settings"]["use_part_settings"] is True
            # a painted seam used to be removed
            s = await before(seam, "marks_v")
            assert (await one(seam))["id"] != s and "use_part_settings" not in (await one(seam))["settings"]
            # a model added to the plate brings its own settings
            both = [{"id": "1#0", "include": True}, {"id": f"+{own['id']}#0", "include": True, "transform": pose(60, 60)}]
            assert (await one(plain, parts=both))["settings"]["use_part_settings"] is True
            edit = await one(plain, parts=both, part_settings={f"+{own['id']}": {"wall_loops": 3}})
            assert edit["settings"]["part_settings"] == {f"+{own['id']}": {"wall_loops": 3}}
            # a part left out does not print, so its settings are not part of the slice
            left_out = await one(plain, parts=[{"id": "1#0", "include": True}, {"id": "5#0", "include": False}], part_settings={"5": {"wall_loops": 9}})
            assert "part_settings" not in left_out["settings"]
            for bad in ("77", "+0123456789ab"):
                with pytest.raises(ValueError, match="unknown part"):
                    w.submit(plain["id"], SliceRequest.from_json({"slots": {"1": 0}, "part_settings": {bad: {"wall_loops": 9}}}))
        finally:
            await w.stop()
            ex.shutdown()
    asyncio.run(go())


def test_a_two_colour_slice_from_before_the_tower_worked_is_not_used_again(tmp_path):
    async def go():
        lib = Library(open_db(tmp_path / "t.db"), tmp_path / "library", executor=ThreadPoolExecutor(1))

        def runner(source, info, req, plan, outdir, report=None, **kw):
            outdir.mkdir(parents=True, exist_ok=True)
            (outdir / "a.gcode").write_text("G1 X1\n")
            return {"gcode": str(outdir / "a.gcode"), "filament_g_per_tool": [1.0, 1.0], "tool_changes": 1, "layout_changed": False}
        w = SliceWorker(lib, lambda: [], runner)
        await w.start()

        async def one(**body):
            s = w.submit(m["id"], SliceRequest.from_json({"slots": {"1": 0, "2": 1}, **body}))
            while lib.get_slice(s["id"])["status"] != "done":
                await asyncio.sleep(0.01)
            return lib.get_slice(s["id"])

        async def before(**body):
            s = await one(**body)
            lib.db.execute("update slices set settings_json=? where id=?", (json.dumps({k: v for k, v in s["settings"].items() if k != "tower_v"}), s["id"]))
            return s["id"]
        try:
            m, _ = await lib.add(build_3mf(tmp_path / "a.3mf", [Obj(1, "A", 1, [Part(2)]), Obj(5, "B", 2, [Part(6)])], plates=[[1, 5]], filaments=["#FF0000", "#0000FF"]), "a.3mf", "phone")
            old, bare, single = await before(), await before(overrides={"enable_prime_tower": False}), await before(slots={"1": 0, "2": 0})
            assert (await one())["id"] != old
            assert (await one(overrides={"enable_prime_tower": False}))["id"] == bare and (await one(slots={"1": 0, "2": 0}))["id"] == single
        finally:
            await w.stop()
    asyncio.run(go())
