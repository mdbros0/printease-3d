"""The designer's hand-painted supports (and blocker/enforcer boxes) survive every edit, and can be switched off."""
import asyncio
import json
import shutil
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from orcaslicer_mcp import orca
from printhub.db import open_db
from printhub.library import combine, edits
from printhub.library.parts import _Model, flatten_model
from printhub.library.presets import validate_setup
from printhub.library.slicing import SliceRequest, plan_tools
from printhub.library.split import split_plate
from printhub.library.store import Library
from printhub.library.strip import strip_3mf
from printhub.library.threemf import ModelInfo, read_3mf, read_support_marks
from printhub.library.toolpath import parse as parse_toolpath
from printhub.library.worker import SliceWorker, run_slice
from painted import BLOCK, ENFORCE, painted_codes, subtypes, tee_3mf
from threemf_build import Obj, Part, build_3mf

PROCESS = "0.20 Balanced – PrintEase"


def pose(x, y, a=1.0, b=0.0, sx=1.0, sz=1.0):
    """4x4 (translation last): turn by the angle with cos a / sin b, scaled, sx = -1 mirrors."""
    return [a * sx, b * sx, 0, 0, -b, a, 0, 0, 0, 0, sz, 0, x, y, 0, 1]


# ---------------------------------------------------------------- finding marks

def test_reading_a_3mf_says_which_plates_have_marks(tmp_path):
    objs = [Obj(1, "painted", 1, [Part(1, extra_attrs={"paint_supports": "4"})]), Obj(2, "plain", 1, [Part(2)]),
            Obj(3, "boxed", 1, [Part(3), Part(4, subtype="support_enforcer")]), Obj(4, "mod", 1, [Part(5), Part(6, subtype="modifier_part")])]
    src = build_3mf(tmp_path / "m.3mf", objs, plates=[[1], [2], [3], [4]], filaments=["#FF0000"])
    assert [p.support_marks for p in read_3mf(src).plates] == [True, False, True, False]
    assert read_support_marks(src) == {1: True, 2: False, 3: True, 4: False}


def test_prusa_painted_supports_count_as_marks(tmp_path):
    src = build_3mf(tmp_path / "p.3mf", [Obj(1, "A", 1, [Part(2, extra_attrs={"slic3rpe:custom_supports": "4"})])], filaments=["#000000"], prusa=True)
    assert read_3mf(src).plates[0].support_marks is True


def test_models_read_before_this_are_checked_once(tmp_path):
    ex = ThreadPoolExecutor(1)
    lib = Library(open_db(tmp_path / "t.db"), tmp_path / "library", executor=ex)
    model, _ = asyncio.run(lib.add(tee_3mf(tmp_path / "up.3mf"), "tee.3mf", "phone"))
    info = model["info"]
    del info["plates"][0]["support_marks"]          # as stored by an earlier version
    lib.db.execute("update models set info_json=? where id=?", (json.dumps(info), model["id"]))
    assert lib.info(lib.get(model["id"])).plates[0].support_marks is None
    assert lib.has_support_marks(model["id"], 1) is True          # a slice asked for before the check ran
    asyncio.run(lib.check_support_marks())
    assert lib.get(model["id"])["info"]["plates"][0]["support_marks"] is True
    ex.shutdown()


# ---------------------------------------------------------------- edits

def edited(tmp_path, parts, added=None, **kw):
    src = tee_3mf(tmp_path / "t.3mf", helper="support_blocker")
    info = read_3mf(src)
    ex = edits.extract_plate(strip_3mf(src, tmp_path / "s.3mf"), tmp_path / "e.3mf", 1, (0, 0))
    edits.apply_edits(ex, tmp_path / "out.3mf", info, 1, parts, added, **kw)
    return tmp_path / "out.3mf"


@pytest.mark.parametrize("tr", [pose(60, 60), pose(128, 128, 0.0, 1.0), pose(128, 128, sx=1.5, sz=1.5), pose(128, 128, sx=-1.0)],
                         ids=["move", "rotate", "scale", "mirror"])
def test_marks_survive_a_move_rotate_scale_and_mirror(tmp_path, tr):
    out = edited(tmp_path, [{"id": "1#0", "include": True, "transform": tr}])
    assert painted_codes(out) == [BLOCK, BLOCK] and "support_blocker" in subtypes(out)


def test_copies_share_the_marks(tmp_path):
    out = edited(tmp_path, [{"id": "1#0", "include": True, "transform": pose(60, 60)}, {"id": "1#1", "include": True, "transform": pose(180, 180)}])
    with zipfile.ZipFile(out) as z:
        assert z.read("3D/3dmodel.model").decode().count('<item objectid="1"') == 2
    assert painted_codes(out) == [BLOCK, BLOCK] and "support_blocker" in subtypes(out)


ADDED = "bbbbbbbbbbbb"


def with_added(tmp_path, helper="support_enforcer", **kw):
    other = tee_3mf(tmp_path / "o.3mf", helper=helper, at=(70, 90), name="other")
    parts = [{"id": "1#0", "include": True, "transform": pose(60, 60)}, {"id": f"+{ADDED}#0", "include": True, "transform": pose(180, 180)}]
    return edited(tmp_path, parts, {ADDED: edits.AddedModel(other, read_3mf(other), "other")}, **kw), other


def test_add_model_to_this_plate_brings_its_marks(tmp_path):
    out, other = with_added(tmp_path)
    assert painted_codes(out) == [BLOCK] * 4
    assert sorted(subtypes(out)) == ["normal_part", "normal_part", "support_blocker", "support_enforcer"]
    # the added object is the same shape in the same place as the flattened mesh the phone shows
    m = _Model(out)
    try:
        oid = [o for o, _t in m.items][1]
        v = m.object_mesh(oid)[0]
        flat = flatten_model(other, read_3mf(other))
        assert np.allclose(v.min(axis=0), flat.verts.min(axis=0), atol=1e-3) and np.allclose(v.max(axis=0), flat.verts.max(axis=0), atol=1e-3)
    finally:
        m.close()


def test_add_model_without_its_marks_when_switched_off(tmp_path):
    out, _ = with_added(tmp_path, keep_support_marks=False)
    assert painted_codes(out) == [BLOCK, BLOCK] and "support_enforcer" not in subtypes(out)   # the plate's own were stripped before


def test_the_phone_is_told_when_an_added_model_has_marks(tmp_path):
    import gzip
    import struct
    from printhub.library.parts import write_flat_file
    src = tee_3mf(tmp_path / "t.3mf")

    def head(marks):
        write_flat_file(src, read_3mf(src), tmp_path / "f.bin.gz", "tee", support_marks=marks)
        raw = gzip.decompress((tmp_path / "f.bin.gz").read_bytes())
        return json.loads(raw[4:4 + struct.unpack_from("<I", raw)[0]])
    assert head(True)["support_marks"] is True and "support_marks" not in head(False)


def marks_of(path, src, **kw):
    """(header parts, {state: [corner arrays, placed like the part is]}) of a marks file."""
    import gzip
    import struct
    from printhub.library.parts import write_marks_file
    if not write_marks_file(src, read_3mf(src), 1, path, **kw):
        return None
    raw = gzip.decompress(path.read_bytes())
    n = struct.unpack_from("<I", raw)[0]
    head, base = json.loads(raw[4:4 + n]), 4 + n + (-(4 + n)) % 4
    tris = sum(p["count"] for p in head["parts"])
    pos = np.frombuffer(raw, "<f4", tris * 9, base).reshape(-1, 3, 3)
    col = np.frombuffer(raw, np.uint8, tris, base + tris * 36)
    out = {}
    for p in head["parts"]:
        m = np.array(p["transform"]).reshape(4, 4)
        for i in range(p["offset"], p["offset"] + p["count"]):
            out.setdefault(int(col[i]), []).append(pos[i] @ m[:3, :3] + m[3, :3])
    return head["parts"], out


def test_marks_file_has_the_painted_faces_where_the_part_stands(tmp_path):
    src = tee_3mf(tmp_path / "t.3mf", transform="0 1 0 -1 0 0 0 0 1")     # turned: the left wing points to -y
    parts, by = marks_of(tmp_path / "m.gz", src)
    assert [p["id"] for p in parts] == ["1#0"] and set(by) == {2} and len(by[2]) == 2
    pts = np.concatenate(by[2])
    assert np.allclose(pts[:, 2], 15) and pts[:, 1].max() <= 123 - 5 + 0.01 and pts[:, 1].min() == pytest.approx(123 - 20, abs=0.01)
    assert set(marks_of(tmp_path / "e.gz", tee_3mf(tmp_path / "e.3mf", paint=ENFORCE))[1]) == {1}


def test_marks_file_cuts_partly_painted_faces(tmp_path):
    from printhub.library.paint import split_leaves
    code = "48803"
    states = [s for _t, s in split_leaves(code, (0, 0, 0), (1, 0, 0), (0, 1, 0))]
    _p, by = marks_of(tmp_path / "m.gz", tee_3mf(tmp_path / "t.3mf", paint=code))
    assert {s: len(v) for s, v in by.items()} == {s: 2 * states.count(s) for s in set(states) if s in (1, 2)}


def test_marks_file_shows_blocker_and_enforcer_boxes(tmp_path):
    assert {s: len(v) for s, v in marks_of(tmp_path / "a.gz", tee_3mf(tmp_path / "a.3mf", paint=None, helper="support_blocker"))[1].items()} == {4: 12}
    assert set(marks_of(tmp_path / "b.gz", tee_3mf(tmp_path / "b.3mf", helper="support_enforcer"))[1]) == {2, 3}
    assert marks_of(tmp_path / "c.gz", tee_3mf(tmp_path / "c.3mf", paint=None)) is None


def test_marks_file_of_an_added_model_fits_its_display_file(tmp_path):
    src = tee_3mf(tmp_path / "t.3mf", at=(60, 70))
    parts, by = marks_of(tmp_path / "m.gz", src, flat=True)
    flat = flatten_model(src, read_3mf(src)).entry.info
    assert len(parts) == 1 and parts[0]["transform"] == flat.transform
    pts = np.concatenate(by[2])
    assert pts[:, 0].min() == pytest.approx(flat.bbox[0], abs=0.01) and pts[:, 1].min() == pytest.approx(flat.bbox[1], abs=0.01)


def test_combine_keeps_the_marks_of_both_models(tmp_path, monkeypatch):
    def arrange(model, vendor, machine, process, outdir, timeout=180, process_extra=None):
        outdir.mkdir(parents=True, exist_ok=True)
        return shutil.copy(model, outdir / "arranged.3mf")
    monkeypatch.setattr(combine.orca, "arrange_3mf", arrange)
    a, b = tee_3mf(tmp_path / "a.3mf", helper="support_blocker"), tee_3mf(tmp_path / "b.3mf", helper="support_enforcer", name="two")
    items = [({"id": "a" * 12, "name": "A"}, a, read_3mf(a), 1), ({"id": "b" * 12, "name": "B"}, b, read_3mf(b), 1)]
    out = combine.build_combined(items, PROCESS, tmp_path / "w")
    assert painted_codes(out) == [BLOCK] * 4 and {"support_blocker", "support_enforcer"} <= set(subtypes(out))
    assert read_3mf(out).plates[0].support_marks is True
    lim = combine.Limits(rod=36, radius=65, lid=90, bed=(256, 256), exclude=[])
    one = combine.build_combined(items, PROCESS, tmp_path / "w2", mode="object", limits=lim)
    assert painted_codes(one) == [BLOCK] * 4 and {"support_blocker", "support_enforcer"} <= set(subtypes(one))


# ---------------------------------------------------------------- the switch

def test_the_switch_is_on_by_default_and_must_be_true_or_false():
    assert SliceRequest.from_json({}).keep_support_marks is True
    assert SliceRequest.from_json({"keep_support_marks": False}).keep_support_marks is False
    with pytest.raises(ValueError, match="keep_support_marks"):
        SliceRequest.from_json({"keep_support_marks": "no"})
    assert validate_setup({"keep_support_marks": False}) == {"keep_support_marks": False}
    with pytest.raises(ValueError, match="keep_support_marks"):
        validate_setup({"keep_support_marks": 1})


def sliced_file(tmp_path, monkeypatch, body):
    """The 3MF handed to OrcaSlicer for one request."""
    seen = []

    def fake(models, ids, *a, **kw):
        seen.append(models[0])
        raise orca.OrcaError("stop here")
    monkeypatch.setattr(orca, "slice_multicolor", fake)
    src = tee_3mf(tmp_path / "t.3mf", helper="support_blocker")
    info = read_3mf(src)
    req = SliceRequest.from_json({"plate": 1, "process": PROCESS, "slots": {"1": 0}, **body})
    from printhub.library.slicing import ToolPlan
    plan = ToolPlan({1: 1}, [0], ["f"], ["#FF0000"], {1}, {})
    with pytest.raises(Exception, match="stop here"):
        run_slice(src, info, req, plan, tmp_path / "out")
    return seen[0]


@pytest.mark.parametrize("body, kept", [({}, True), ({"keep_support_marks": False}, False), ({"overrides": {"supports": False}}, False),
                                        ({"overrides": {"supports": True}}, True)])
def test_a_slice_uses_the_marks_unless_they_or_supports_are_off(tmp_path, monkeypatch, body, kept):
    f = sliced_file(tmp_path, monkeypatch, body)
    assert bool(painted_codes(f)) is kept and ("support_blocker" in subtypes(f)) is kept


def test_the_switch_is_part_of_the_reuse_key_only_where_there_are_marks(tmp_path):
    async def go():
        ex = ThreadPoolExecutor(1)
        lib = Library(open_db(tmp_path / "t.db"), tmp_path / "library", executor=ex)

        def runner(source, info, req, plan, outdir, report=None, **kw):
            outdir.mkdir(parents=True, exist_ok=True)
            (outdir / "a.gcode").write_text("G1 X1\n")
            return {"gcode": str(outdir / "a.gcode"), "filament_g_per_tool": [1.0], "tool_changes": 0, "layout_changed": False}
        w = SliceWorker(lib, lambda: [], runner)
        await w.start()

        async def one(mid, **body):
            s = w.submit(mid, SliceRequest.from_json({"slots": {"1": 0}, **body}))
            while lib.get_slice(s["id"])["status"] != "done":
                await asyncio.sleep(0.01)
            return lib.get_slice(s["id"])
        try:
            marked, _ = await lib.add(tee_3mf(tmp_path / "a.3mf"), "marked.3mf", "phone")
            plain, _ = await lib.add(tee_3mf(tmp_path / "b.3mf", paint=None), "plain.3mf", "phone")
            on = await one(marked["id"])
            old = {k: v for k, v in on["settings"].items() if k != "keep_support_marks"}
            lib.db.execute("update slices set settings_json=? where id=?", (json.dumps(old), on["id"]))   # sliced before the marks were kept
            new = await one(marked["id"])
            off = await one(marked["id"], keep_support_marks=False)
            assert len({on["id"], new["id"], off["id"]}) == 3
            assert new["settings"]["keep_support_marks"] is True and off["settings"]["keep_support_marks"] is False
            assert (await one(marked["id"]))["id"] == new["id"]
            p = await one(plain["id"])
            assert "keep_support_marks" not in p["settings"] and (await one(plain["id"], keep_support_marks=False))["id"] == p["id"]
            # a plain plate with a marked model on it has marks too
            both = await one(plain["id"], parts=[{"id": "1#0", "include": True}, {"id": f"+{marked['id']}#0", "include": True, "transform": pose(60, 60)}])
            assert both["settings"]["keep_support_marks"] is True
        finally:
            await w.stop()
            ex.shutdown()
    asyncio.run(go())


def test_only_where_painted_becomes_auto_when_the_marks_are_switched_off(tmp_path, monkeypatch):
    """Else a plate that needs support would print with none."""
    seen = []

    def fake(models, ids, req, *a, **kw):
        seen.append(req.overrides["support_coverage"])
        raise orca.OrcaError("stop here")
    monkeypatch.setattr("printhub.library.worker._run_orca", fake)
    src = tee_3mf(tmp_path / "t.3mf")
    info = read_3mf(src)
    for keep in (True, False):
        req = SliceRequest.from_json({"plate": 1, "process": PROCESS, "slots": {"1": 0}, "keep_support_marks": keep,
                                      "overrides": {"supports": True, "support_coverage": "painted"}})
        with pytest.raises(Exception, match="stop here"):
            run_slice(src, info, req, plan_tools(info, info.plates[0], req.slots, []), tmp_path / str(keep))
    assert seen == ["painted", "auto"]


# ---------------------------------------------------------------- real slices

try:
    orca.find_exe()
    HAVE = (orca.profiles_root(orca.find_exe()) / "Elegoo" / "process" / "PrintEase").is_dir()
except orca.OrcaError:
    HAVE = False


def support_sides(gcode, axis=0, about=None):
    """Support segments well left and well right of the model's middle along an axis."""
    types, _l, seg, attrs, _t = parse_toolpath(gcode)
    sup = np.isin(np.asarray(attrs[0]), [i for i, t in enumerate(types) if "support" in t.lower()])
    p = np.asarray(seg[axis])
    mid = about if about is not None else (p[~sup].min() + p[~sup].max()) / 2
    return int((p[sup] < mid - 6).sum()), int((p[sup] > mid + 6).sum())


@pytest.mark.skipif(not HAVE, reason="needs OrcaSlicer and the PrintEase presets")
def test_real_slices_differ_with_the_marks_on_and_off(tmp_path):
    src = tee_3mf(tmp_path / "tee.3mf")     # the left wing is painted "no support here"
    info = read_3mf(src)

    def go(name, **body):
        body.setdefault("overrides", {"supports": True, "support_style": "grid"})
        req = SliceRequest.from_json({"plate": 1, "process": PROCESS, "slots": {"1": 0}, **body})
        return run_slice(src, info, req, plan_tools(info, info.plates[0], req.slots, []), tmp_path / name)["gcode"]
    turned = [{"id": "1#0", "include": True, "transform": pose(128, 128, 0.0, 1.0)}]     # left wing now points to -y
    mirrored = [{"id": "1#0", "include": True, "transform": pose(128, 128, sx=-1.0)}]
    with ThreadPoolExecutor(3) as ex:
        jobs = {n: ex.submit(go, n, **b) for n, b in {"on": {}, "off": {"keep_support_marks": False}, "none": {"overrides": {"supports": False}},
                                                      "turned": {"parts": turned}, "mirrored": {"parts": mirrored}}.items()}
        g = {n: j.result() for n, j in jobs.items()}
    on, off = support_sides(g["on"]), support_sides(g["off"])
    assert on[0] == 0 and on[1] > 0 and off[0] > 0 and off[1] > 0
    assert support_sides(g["none"]) == (0, 0)
    t = support_sides(g["turned"], axis=1)
    assert t[0] == 0 and t[1] > 0
    m = support_sides(g["mirrored"])
    assert m[0] > 0 and m[1] == 0


@pytest.mark.skipif(not HAVE, reason="needs OrcaSlicer and the PrintEase presets")
def test_real_combine_of_two_marked_models_keeps_one_wing_free_on_each(tmp_path):
    a, b = tee_3mf(tmp_path / "a.3mf"), tee_3mf(tmp_path / "b.3mf", paint=None, helper="support_blocker", name="two")
    items = [({"id": "a" * 12, "name": "A"}, a, read_3mf(a), 1), ({"id": "b" * 12, "name": "B"}, b, read_3mf(b), 1)]
    out = combine.build_combined(items, PROCESS, tmp_path / "w", supports=True)
    info = read_3mf(out)
    from printhub.library.parts import plate_parts
    boxes = [p.bbox for p in plate_parts(out, info, 1)[0]]
    assert len(boxes) == 2

    def go(keep):
        req = SliceRequest.from_json({"plate": 1, "process": PROCESS, "slots": {"1": 0}, "keep_support_marks": keep,
                                      "overrides": {"supports": True, "support_style": "grid"}})
        g = run_slice(out, info, req, plan_tools(info, info.plates[0], req.slots, []), tmp_path / f"s{keep}")["gcode"]
        types, _l, seg, attrs, _t = parse_toolpath(g)
        sup = np.isin(np.asarray(attrs[0]), [i for i, t in enumerate(types) if "support" in t.lower()])
        x, y = np.asarray(seg[0])[sup], np.asarray(seg[1])[sup]
        wings = []
        for bx in boxes:     # Orca may turn a part while arranging: look along its long side
            q, lo, hi, w, wlo, whi = (x, bx[0], bx[3], y, bx[1], bx[4]) if bx[3] - bx[0] > bx[4] - bx[1] else (y, bx[1], bx[4], x, bx[0], bx[3])
            near = (w > wlo - 2) & (w < whi + 2)
            mid = (lo + hi) / 2
            wings.append((int((near & (q > lo - 2) & (q < mid - 6)).sum()), int((near & (q > mid + 6) & (q < hi + 2)).sum())))
        return wings
    with ThreadPoolExecutor(2) as ex:
        on, off = ex.map(go, (True, False))
    assert all(min(w) == 0 and max(w) > 0 for w in on), on
    assert all(min(w) > 0 for w in off), off


@pytest.mark.skipif(not HAVE, reason="needs OrcaSlicer and the PrintEase presets")
def test_real_slice_supports_only_the_painted_wing(tmp_path):
    src = tee_3mf(tmp_path / "tee.3mf", paint=ENFORCE)
    info = read_3mf(src)

    def go(coverage, style):
        req = SliceRequest.from_json({"plate": 1, "process": PROCESS, "slots": {"1": 0},
                                      "overrides": {"supports": True, "support_style": style, "support_coverage": coverage}})
        return support_sides(run_slice(src, info, req, plan_tools(info, info.plates[0], req.slots, []), tmp_path / (coverage + style))["gcode"])
    with ThreadPoolExecutor(3) as ex:
        painted, trees, auto = ex.map(go, ("painted", "painted", "auto"), ("grid", "trees", "grid"))
    assert painted[0] > 0 and painted[1] == 0
    assert trees[0] > 0 and trees[1] == 0
    assert auto[0] > 0 and auto[1] > 0


@pytest.mark.skipif(not HAVE, reason="needs OrcaSlicer and the PrintEase presets")
def test_real_slice_with_critical_only_also_supports_what_is_painted(tmp_path):
    src = tee_3mf(tmp_path / "tee.3mf", paint=ENFORCE)
    info = read_3mf(src)

    def go(marks):
        req = SliceRequest.from_json({"plate": 1, "process": PROCESS, "slots": {"1": 0}, "keep_support_marks": marks,
                                      "overrides": {"supports": True, "support_coverage": "critical"}})
        return support_sides(run_slice(src, info, req, plan_tools(info, info.plates[0], req.slots, []), tmp_path / str(marks))["gcode"])
    (left, right), (left_off, right_off) = go(True), go(False)
    assert left > left_off * 1.1 and abs(right - right_off) < right_off * 0.05, (left, right, left_off, right_off)


@pytest.mark.skipif(not HAVE, reason="needs OrcaSlicer and the PrintEase presets")
def test_real_slice_of_a_split_model_keeps_the_blocked_wings_free(tmp_path):
    src = tee_3mf(tmp_path / "pair.3mf", pair=30)
    r = split_plate(src, read_3mf(src), 1, "Tee", PROCESS, tmp_path / "w")
    info = read_3mf(r.path)

    def go(keep):
        req = SliceRequest.from_json({"plate": 1, "process": PROCESS, "slots": {"1": 0}, "keep_support_marks": keep,
                                      "overrides": {"supports": True, "support_style": "grid"}})
        return support_sides(run_slice(r.path, info, req, plan_tools(info, info.plates[0], req.slots, []), tmp_path / str(keep))["gcode"])
    with ThreadPoolExecutor(2) as ex:
        on, off = ex.map(go, (True, False))
    assert r.pieces == 2 and on[0] == 0 and on[1] > 0 and off[0] > 0 and off[1] > 0
