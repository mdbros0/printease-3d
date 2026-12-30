import json
import math
import re
import zipfile
from pathlib import Path

import numpy as np
import pytest

from orcaslicer_mcp import orca
from printhub.library import edits
from printhub.library.parts import SHIFT, plate_parts
from printhub.library.slicing import SliceRequest, plan_tools
from printhub.library.strip import strip_3mf
from printhub.library.threemf import read_3mf
from printhub.library.toolpath import parse as parse_toolpath
from printhub.library.worker import SliceFailed, run_slice
from threemf_build import Obj, Part, build_3mf

MODELS = Path(__file__).resolve().parents[2] / "models" / "spike3mf"
PASTA = MODELS / "Pasta+Playset_Pasta+Box,+Noodles,+Bowl+&+Funny+Fork.3mf"
SOAP = MODELS / "soapdish_box_base_lid.3mf"
PROCESS = "0.20 Balanced – PrintEase"

# the builder's tetrahedron is 10 x 10 x 10 mm with its corner at the origin
TET = 10.0


def three_plate(tmp_path, instances=None):
    """6 tetrahedra on 3 plates (2 each) on the assumed 200 mm bed: plate origins (0,0) (240,0) (0,-240).
    G-code frame positions (x, 60) with x = 50, 90."""
    objs = [Obj(i, f"o{i}", 1 if i % 2 else 2, [Part(i)]) for i in range(1, 7)]
    src = build_3mf(tmp_path / "m.3mf", objs, plates=[[1, 2], [3, 4], [5, 6]], filaments=["#FF0000", "#00FF00"])
    origins = {1: (0, 0), 2: (240, 0), 3: (0, -240)}
    with zipfile.ZipFile(src) as z:
        files = {n: z.read(n) for n in z.namelist()}
    root = files["3D/3dmodel.model"].decode()
    for i in range(1, 7):
        plate = (i + 1) // 2
        ox, oy = origins[plate]
        gx = 50 + 40 * ((i + 1) % 2)
        root = root.replace(f'<item objectid="{i}"/>', f'<item objectid="{i}" transform="1 0 0 0 1 0 0 0 1 {ox + gx} {oy + 60} 0"/>')
    files["3D/3dmodel.model"] = root.encode()
    with zipfile.ZipFile(src, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return src


def instances(ms):
    """[(object_id, instance_id)] of the plate model_instance entries."""
    return re.findall(r'<model_instance>\s*<metadata key="object_id" value="(\d+)"\s*/>\s*'
                      r'<metadata key="instance_id" value="(\d+)"', ms)


def items_of(path):
    with zipfile.ZipFile(path) as z:
        data = z.read("3D/3dmodel.model").decode()
        ms = z.read("Metadata/model_settings.config").decode()
    items = re.findall(r'<item objectid="(\d+)"[^>]*?transform="([^"]*)"', data)
    return [(o, [float(v) for v in t.split()]) for o, t in items], ms


def matrix(x, y, z=0.0, rot=None):
    r = rot or [1, 0, 0, 0, 1, 0, 0, 0, 1]
    return [r[0], r[1], r[2], 0, r[3], r[4], r[5], 0, r[6], r[7], r[8], 0, x, y, z, 1]


def stripped_and_extracted(tmp_path, plate):
    src = three_plate(tmp_path)
    info = read_3mf(src)
    st = strip_3mf(src, tmp_path / "st.3mf")
    from printhub.library.parts import plate_origin
    return src, info, edits.extract_plate(st, tmp_path / "plate.3mf", plate, plate_origin(src, info, plate))


# ------------------------------------------------------------ extract

def test_extract_plate_keeps_only_plate_items_and_shifts(tmp_path):
    src, info, ex = stripped_and_extracted(tmp_path, 3)
    items, ms = items_of(ex)
    assert [o for o, _ in items] == ["5", "6"]
    # G-code xy = file xy - grid origin; the extracted file holds that minus SHIFT
    assert items[0][1][9:12] == pytest.approx([50 - SHIFT[0], 60 - SHIFT[1], 0])
    assert items[1][1][9:12] == pytest.approx([90 - SHIFT[0], 60 - SHIFT[1], 0])
    assert ms.count("<plate>") == 1 and 'key="plater_id" value="1"' in ms
    assert instances(ms) == [("5", "0"), ("6", "0")]
    assert json.loads(zipfile.ZipFile(ex).read(edits.SIDECAR))["ids"] == ["5#0", "6#0"]
    assert [p.id for p in plate_parts(src, info, 3)[0]] == ["5#0", "6#0"]


def test_extract_plates_keeps_items_of_several_plates(tmp_path):
    from printhub.library.parts import plate_origin
    src = three_plate(tmp_path)
    info = read_3mf(src)
    st = strip_3mf(src, tmp_path / "st.3mf")
    plates = [(p, plate_origin(src, info, p)) for p in (1, 3)]
    ex = edits.extract_plates(st, tmp_path / "two.3mf", plates)
    one = edits.extract_plate(st, tmp_path / "one.3mf", 1, plates[0][1])
    three = edits.extract_plate(st, tmp_path / "three.3mf", 3, plates[1][1])
    items, ms = items_of(ex)
    # each plate's items keep their own plate-relative place
    assert items == items_of(one)[0] + items_of(three)[0]
    assert ms.count("<plate>") == 1 and 'key="plater_id" value="1"' in ms
    assert sorted(instances(ms)) == sorted(instances(items_of(one)[1]) + instances(items_of(three)[1]))
    ids = json.loads(zipfile.ZipFile(ex).read(edits.SIDECAR))["ids"]
    assert ids == json.loads(zipfile.ZipFile(one).read(edits.SIDECAR))["ids"] + ["5#0", "6#0"]


def test_extract_renumbers_instances(tmp_path):
    objs = [Obj(1, "a", 1, [Part(1)])]
    src = build_3mf(tmp_path / "m.3mf", objs, plates=[[1], [1]], filaments=["#FF0000"])
    with zipfile.ZipFile(src) as z:
        files = {n: z.read(n) for n in z.namelist()}
    files["3D/3dmodel.model"] = files["3D/3dmodel.model"].decode().replace(
        '<item objectid="1"/>', '<item objectid="1" transform="1 0 0 0 1 0 0 0 1 50 50 0"/>'
        '<item objectid="1" transform="1 0 0 0 1 0 0 0 1 290 50 0"/>').encode()
    ms = files["Metadata/model_settings.config"].decode()
    first = ms.index('<metadata key="instance_id" value="0"/>', ms.index('value="2"'))
    files["Metadata/model_settings.config"] = (ms[:first] + '<metadata key="instance_id" value="1"/>'
                                               + ms[first + len('<metadata key="instance_id" value="0"/>'):]).encode()
    with zipfile.ZipFile(src, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    info = read_3mf(src)
    assert [p.id for p in plate_parts(src, info, 2)[0]] == ["1#1"]
    ex = edits.extract_plate(strip_3mf(src, tmp_path / "s.3mf"), tmp_path / "e.3mf", 2, (240, 0))
    _, ms = items_of(ex)
    assert instances(ms) == [("1", "0")]     # the kept instance was "1"; it is the object's only one now
    assert json.loads(zipfile.ZipFile(ex).read(edits.SIDECAR))["ids"] == ["1#1"]


# ------------------------------------------------------------ edits

def test_skip_removes_item(tmp_path):
    src, info, ex = stripped_and_extracted(tmp_path, 1)
    out = tmp_path / "e.3mf"
    foot = edits.apply_edits(ex, out, info, 1, [{"id": "1#0", "include": False}, {"id": "2#0", "include": True}])
    items, ms = items_of(out)
    assert [o for o, _ in items] == ["2"]
    assert instances(ms) == [("2", "0")]
    assert len(foot) == 1
    assert json.loads(zipfile.ZipFile(out).read(edits.SIDECAR))["ids"] == ["2#0"]


def test_transform_written_world_space(tmp_path):
    src, info, ex = stripped_and_extracted(tmp_path, 1)
    out = tmp_path / "e.3mf"
    foot = edits.apply_edits(ex, out, info, 1, [{"id": "1#0", "include": True, "transform": matrix(120, 130)}])
    items, _ = items_of(out)
    t = dict(items)["1"]
    assert t[9:12] == pytest.approx([120 - SHIFT[0], 130 - SHIFT[1], 0])      # G-code frame - SHIFT
    assert dict(items)["2"][9] == pytest.approx(90 - SHIFT[0])                  # the unlisted part is untouched
    assert foot == [[120, 130, 120 + TET, 130 + TET]]


def test_drop_to_bed_uses_full_mesh(tmp_path):
    # flipping the tetrahedron about x (y, z -> -y, -z) puts its lowest vertex at z = -10
    src, info, ex = stripped_and_extracted(tmp_path, 1)
    out = tmp_path / "e.3mf"
    flip = matrix(100, 100, 77, rot=[1, 0, 0, 0, -1, 0, 0, 0, -1])
    foot = edits.apply_edits(ex, out, info, 1, [{"id": "1#0", "include": True, "transform": flip}])
    t = dict(items_of(out)[0])["1"]
    assert t[11] == pytest.approx(TET)      # z recomputed, the 77 from the phone is ignored
    assert foot[0][1] == pytest.approx(100 - TET) and foot[0][3] == pytest.approx(100)


def test_edits_on_plate_three_use_plate_offset(tmp_path):
    src, info, ex = stripped_and_extracted(tmp_path, 3)
    out = tmp_path / "e.3mf"
    foot = edits.apply_edits(ex, out, info, 3, [{"id": "6#0", "include": True, "transform": matrix(150, 160)},
                                                {"id": "5#0", "include": True}])
    items, _ = items_of(out)
    assert dict(items)["6"][9:11] == pytest.approx([150 - SHIFT[0], 160 - SHIFT[1]])   # no -240 row offset
    assert foot[0] == [150, 160, 160, 170]
    assert foot[1] == [50, 60, 60, 70]       # an unchanged part keeps its pose
    with pytest.raises(ValueError):
        edits.apply_edits(ex, out, info, 3, [{"id": "1#0", "include": True}])


def test_expected_tools_from_included_parts(tmp_path):
    src = three_plate(tmp_path)
    info = read_3mf(src)
    plate = info.plate(1)
    assert plate.colours == [1, 2]
    full = plan_tools(info, plate, {1: 0, 2: 1}, [])
    assert full.expected_tools == {1, 2}
    one = plan_tools(info, plate, {1: 0}, [], colours=[1])     # the colour-2 part is skipped
    assert one.expected_tools == {1} and one.tool_trays == [0]


def test_rejects_unknown_part_id_and_none_included():
    ids = {"1#0", "2#0"}
    with pytest.raises(ValueError, match="unknown part"):
        edits.validate_parts([{"id": "9#0", "include": True}], ids)
    with pytest.raises(ValueError, match="Include at least one part"):
        edits.validate_parts([{"id": "1#0", "include": False}, {"id": "2#0", "include": False}], ids)
    with pytest.raises(ValueError, match="16 finite"):
        edits.validate_parts([{"id": "1#0", "include": True, "transform": [1] * 15 + [float("nan")]}], ids)
    with pytest.raises(ValueError, match="listed twice"):
        edits.validate_parts([{"id": "1#0"}, {"id": "1#0"}])
    with pytest.raises(ValueError, match="invertible"):
        edits.validate_parts([{"id": "1#0", "transform": matrix(0, 0, rot=[0] * 9)}])
    ok = edits.validate_parts([{"id": "1#0", "include": True, "transform": matrix(1, 2)}], ids)
    assert ok[0]["transform"][12:15] == [1.0, 2.0, 0.0]


def test_submit_rejects_bad_parts(tmp_path):
    import asyncio

    from test_worker import _setup

    lib, mid, worker = _setup(tmp_path, lambda *a, **k: {})

    def submit(parts):
        async def main():
            await worker.start()
            try:
                return worker.submit(mid, SliceRequest(1, "P", {}, {1: 0, 2: 1}, parts=parts))
            finally:
                await worker.stop()
        return asyncio.run(main())

    with pytest.raises(ValueError, match="unknown part"):
        submit([{"id": "7#0", "include": True, "transform": None}])
    with pytest.raises(ValueError, match="Include at least one part"):
        submit([{"id": "1#0", "include": False, "transform": None}])
    row = submit([{"id": "1#0", "include": True, "transform": None}])
    assert lib.get_slice(row["id"])["settings"]["parts"] == [{"id": "1#0", "include": True, "transform": None}]


# ------------------------------------------------------------ run_slice with a fake CLI

def _gcode(path, boxes, types=("Outer wall",)):
    """A G-code with one extruded square outline per box [x0, y0, x1, y1]."""
    lines = [";LAYER_CHANGE", ";Z:0.2", ";HEIGHT:0.2"]
    for b in boxes:
        lines.append(f";TYPE:{types[0]}")
        lines.append(f"G1 X{b[0]} Y{b[1]} F6000")
        for x, y in ((b[2], b[1]), (b[2], b[3]), (b[0], b[3]), (b[0], b[1])):
            lines.append(f"G1 X{x} Y{y} E{abs(x + y) / 10:.3f}")
    lines.append("T1")
    path.write_text("\n".join(lines) + "\n")
    return path


class FakeCli:
    def __init__(self, tmp_path, boxes, fail_first=None, grams=(1.0, 2.0)):
        self.calls, self.boxes, self.tmp, self.fail_first, self.grams = [], boxes, tmp_path, fail_first, list(grams)

    def __call__(self, models, ids, *a, arrange, plate, **kw):
        self.calls.append({"model": Path(models[0]), "bytes": Path(models[0]).read_bytes(), "arrange": arrange, "plate": plate, "orient": kw.get("orient", False)})
        if self.fail_first and len(self.calls) == 1:
            raise orca.OrcaError(self.fail_first)
        g = _gcode(self.tmp / "out" / "plate_1.gcode", self.boxes(self.calls[-1]) if callable(self.boxes) else self.boxes)
        return {"gcode": str(g), "filament_g_per_tool": self.grams, "estimated_time": "1h", "filament_g": "3",
                "layers": "1", "tool_changes": 2}


def _plan(info, plate, parts=None, colours=None):
    return plan_tools(info, info.plate(plate), {1: 0, 2: 1}, [], colours)


def test_unedited_3mf_slices_the_single_plate_extract(tmp_path, monkeypatch):
    src = build_3mf(tmp_path / "s.3mf", [Obj(1, "a", 1, [Part(1)]), Obj(2, "b", 2, [Part(2)])],
                    plates=[[1, 2]], filaments=["#FF0000", "#00FF00"])
    info = read_3mf(src)
    plan = _plan(info, 1)
    cli = FakeCli(tmp_path, [[0, 0, 10, 10]] * 2)
    monkeypatch.setattr(orca, "slice_multicolor", cli)
    r = run_slice(src, info, SliceRequest(1, PROCESS, {}, {1: 0, 2: 1}), plan, tmp_path / "out")
    (call,) = cli.calls
    assert call["arrange"] is False and call["plate"] == 1 and not r["layout_changed"]
    assert call["model"].name == "plate.3mf"      # every 3MF goes through extract_plate
    items, _ = items_of(call["model"])
    assert items[0][1][9:11] == pytest.approx([-SHIFT[0], -SHIFT[1]])


def test_stl_keeps_phase2_path(tmp_path, monkeypatch):
    from test_parts import write_stl
    from printhub.library.threemf import read_stl
    stl = write_stl(tmp_path / "c.stl", [((10, 10, 5), (20, 10, 5), (10, 20, 5)),
                                         ((10, 10, 5), (10, 10, 15), (20, 10, 5))])
    info = read_stl(stl)
    cli = FakeCli(tmp_path, [[0, 0, 1, 1]], grams=(1.0,))
    monkeypatch.setattr(orca, "slice_multicolor", cli)
    plan = plan_tools(info, info.plate(1), {1: 0}, [])
    run_slice(stl, info, SliceRequest(1, PROCESS, {}, {1: 0}), plan, tmp_path / "out")
    assert cli.calls[0]["model"] == stl and cli.calls[0]["arrange"] is True


def _stl_info(tmp_path):
    from test_parts import write_stl
    from printhub.library.threemf import read_stl
    stl = write_stl(tmp_path / "c.stl", [((10, 10, 5), (20, 10, 5), (10, 20, 5)),
                                         ((10, 10, 5), (10, 10, 15), (20, 10, 5))])
    return stl, read_stl(stl)


def test_orient_is_off_by_default_and_follows_the_request_for_an_stl(tmp_path, monkeypatch):
    stl, info = _stl_info(tmp_path)
    cli = FakeCli(tmp_path, [[0, 0, 1, 1]], grams=(1.0,))
    monkeypatch.setattr(orca, "slice_multicolor", cli)
    plan = plan_tools(info, info.plate(1), {1: 0}, [])
    run_slice(stl, info, SliceRequest(1, PROCESS, {}, {1: 0}), plan, tmp_path / "out")
    run_slice(stl, info, SliceRequest(1, PROCESS, {}, {1: 0}, orient=True), plan, tmp_path / "out")
    assert [c["orient"] for c in cli.calls] == [False, True]


def test_orient_skips_a_3mf_whose_layout_is_kept(tmp_path, monkeypatch):
    src = build_3mf(tmp_path / "s.3mf", [Obj(1, "a", 1, [Part(1)]), Obj(2, "b", 2, [Part(2)])],
                    plates=[[1, 2]], filaments=["#FF0000", "#00FF00"])
    info = read_3mf(src)
    cli = FakeCli(tmp_path, [[0, 0, 10, 10]] * 2)
    monkeypatch.setattr(orca, "slice_multicolor", cli)
    run_slice(src, info, SliceRequest(1, PROCESS, {}, {1: 0, 2: 1}, orient=True), _plan(info, 1), tmp_path / "out")
    assert cli.calls[0]["orient"] is False   # orienting would break the designer's arranged plate


def test_orient_skips_a_multi_plate_3mf_even_when_arranging(tmp_path, monkeypatch):
    src = build_3mf(tmp_path / "s.3mf", [Obj(1, "a", 1, [Part(1)]), Obj(2, "b", 2, [Part(2)])],
                    plates=[[1], [2]], filaments=["#FF0000", "#00FF00"])
    info = read_3mf(src)
    cli = FakeCli(tmp_path, [[0, 0, 10, 10]], grams=(1.0,))
    monkeypatch.setattr(orca, "slice_multicolor", cli)
    plan = plan_tools(info, info.plate(1), {1: 0}, [])
    run_slice(src, info, SliceRequest(1, PROCESS, {}, {1: 0}, arrange=True, orient=True), plan, tmp_path / "out")
    assert cli.calls[0]["orient"] is False


def test_orient_applies_to_a_single_plate_3mf_that_is_rearranged(tmp_path, monkeypatch):
    src = build_3mf(tmp_path / "s.3mf", [Obj(1, "a", 1, [Part(1)]), Obj(2, "b", 2, [Part(2)])],
                    plates=[[1, 2]], filaments=["#FF0000", "#00FF00"])
    info = read_3mf(src)
    cli = FakeCli(tmp_path, [[0, 0, 10, 10]] * 2)
    monkeypatch.setattr(orca, "slice_multicolor", cli)
    run_slice(src, info, SliceRequest(1, PROCESS, {}, {1: 0, 2: 1}, arrange=True, orient=True), _plan(info, 1), tmp_path / "out")
    assert cli.calls[0]["orient"] is True


def test_edited_stl_applies_the_transform(tmp_path, monkeypatch):
    from test_parts import write_stl
    from printhub.library.threemf import read_stl
    stl = write_stl(tmp_path / "c.stl", [((10, 10, 5), (20, 10, 5), (10, 20, 5)),
                                         ((10, 10, 5), (10, 10, 15), (20, 10, 5)),
                                         ((20, 10, 5), (10, 20, 5), (10, 10, 15)),
                                         ((10, 20, 5), (20, 10, 5), (20, 20, 5))])
    info = read_stl(stl)
    ps, _ = plate_parts(stl, info, 1)
    assert [p.id for p in ps] == ["1#0"]
    # the editor pose is centred on the bed, so a 10 x 10 mm part spans 123-133; move it by (-100, -90)
    parts = edits.validate_parts([{"id": "1#0", "include": True, "transform": matrix(-100, -90)}])
    cli = FakeCli(tmp_path, [[23, 33, 33, 43]], grams=(1.0,))
    monkeypatch.setattr(orca, "slice_multicolor", cli)
    plan = plan_tools(info, info.plate(1), {1: 0}, [])
    r = run_slice(stl, info, SliceRequest(1, PROCESS, {}, {1: 0}, parts=parts), plan, tmp_path / "out")
    (call,) = cli.calls
    assert call["model"].name == "edited.3mf" and call["arrange"] is False and not r["layout_changed"]
    with zipfile.ZipFile(call["model"]) as z:
        tr = re.search(r'<item[^>]*transform="([^"]*)"', z.read("3D/3dmodel.model").decode()).group(1)
    assert [float(v) for v in tr.split()[9:11]] == pytest.approx([-100 - SHIFT[0], -90 - SHIFT[1]])


def test_multi_plate_slices_a_single_plate_extract(tmp_path, monkeypatch):
    src = three_plate(tmp_path)
    info = read_3mf(src)
    cli = FakeCli(tmp_path, [[50, 60, 60, 70], [90, 60, 100, 70]])
    monkeypatch.setattr(orca, "slice_multicolor", cli)
    r = run_slice(src, info, SliceRequest(3, PROCESS, {}, {1: 0, 2: 1}), _plan(info, 3), tmp_path / "out")
    (call,) = cli.calls
    assert call["plate"] == 1 and call["model"].name == "plate.3mf" and not r["layout_changed"]
    assert [o for o, _ in items_of(call["model"])[0]] == ["5", "6"]


def test_dropped_part_fails_the_slice(tmp_path, monkeypatch):
    src = three_plate(tmp_path)
    info = read_3mf(src)
    monkeypatch.setattr(orca, "slice_multicolor", FakeCli(tmp_path, [[50, 60, 60, 70]]))   # part 6 is missing
    with pytest.raises(SliceFailed, match=r"Part o6 is missing from the slice"):
        run_slice(src, info, SliceRequest(3, PROCESS, {}, {1: 0, 2: 1}), _plan(info, 3), tmp_path / "out")


def test_edited_slice_checks_position(tmp_path, monkeypatch):
    src = three_plate(tmp_path)
    info = read_3mf(src)
    parts = [{"id": "5#0", "include": True, "transform": matrix(120, 130)}, {"id": "6#0", "include": False}]
    req = SliceRequest(3, PROCESS, {}, {1: 0}, parts=edits.validate_parts(parts))
    plan = _plan(info, 3, colours=[1])
    monkeypatch.setattr(orca, "slice_multicolor", FakeCli(tmp_path, [[120, 130, 130, 140]], grams=(1.0,)))
    r = run_slice(src, info, req, plan, tmp_path / "out")
    assert not r["layout_changed"]
    monkeypatch.setattr(orca, "slice_multicolor", FakeCli(tmp_path, [[50, 60, 60, 70]], grams=(1.0,)))   # printed where it was
    with pytest.raises(SliceFailed, match="did not slice where they were placed|missing from the slice"):
        run_slice(src, info, req, plan, tmp_path / "out")


def test_extents_match_tolerates_thin_tips_but_not_a_wrong_position():
    foot = [[100.0, 100.0, 200.0, 140.0]]
    box = lambda x0, y0, x1, y1: np.array([[x0, y0], [x1, y1]], dtype=float)
    assert edits.extents_match(box(100.3, 100.3, 199.7, 139.7), foot)
    assert edits.extents_match(box(101.5, 100.5, 197.0, 139.0), foot)       # a sharp tip retreats about 1-3 mm
    assert not edits.extents_match(box(98.0, 100.0, 200.0, 140.0), foot)    # reaches 2 mm outside
    assert not edits.extents_match(box(115.0, 100.0, 200.0, 140.0), foot)   # a quarter of the part is not there
    assert not edits.extents_match(box(110.0, 110.0, 210.0, 150.0), foot)   # shifted by 10 mm


def test_edited_slice_printed_in_the_wrong_place_fails(tmp_path, monkeypatch):
    src = three_plate(tmp_path)
    info = read_3mf(src)
    parts = edits.validate_parts([{"id": "5#0", "include": True, "transform": matrix(120, 130)},
                                  {"id": "6#0", "include": False}])
    req = SliceRequest(3, PROCESS, {}, {1: 0}, parts=parts)
    # overlaps the expected footprint (so the part is not "missing") but reaches 10 mm past it
    monkeypatch.setattr(orca, "slice_multicolor", FakeCli(tmp_path, [[125, 135, 140, 145]], grams=(1.0,)))
    with pytest.raises(SliceFailed, match="did not slice where they were placed"):
        run_slice(src, info, req, _plan(info, 3, colours=[1]), tmp_path / "out")


def test_edited_slice_off_bed_falls_back_to_arrange(tmp_path, monkeypatch):
    src = three_plate(tmp_path)
    info = read_3mf(src)
    parts = edits.validate_parts([{"id": "5#0", "include": True, "transform": matrix(900, 130)}])
    req = SliceRequest(3, PROCESS, {}, {1: 0}, parts=parts)
    cli = FakeCli(tmp_path, [[10, 10, 20, 20]], fail_first="plate 1: Found Object partly inside, can not be sliced", grams=(1.0,))
    monkeypatch.setattr(orca, "slice_multicolor", cli)
    r = run_slice(src, info, req, _plan(info, 3, colours=[1]), tmp_path / "out")
    assert [c["arrange"] for c in cli.calls] == [False, True] and r["layout_changed"]
    assert cli.calls[1]["model"].name == "edited.3mf"      # edits other than position are kept


# ------------------------------------------------------------ real OrcaSlicer (slices and arranges only)

def _have_orca() -> bool:
    try:
        orca.find_exe()
        return True
    except Exception:  # noqa: BLE001
        return False


real = pytest.mark.skipif(not (_have_orca() and PASTA.is_file() and SOAP.is_file()),
                          reason="needs OrcaSlicer and the spike 3MFs in models/spike3mf")


def _pts(res):
    return edits.model_points(parse_toolpath(Path(res["gcode"])))


def _slice_real(model, tmp_path, plate, slots, parts=None, colours=None):
    info = read_3mf(model)
    plan = plan_tools(info, info.plate(plate), slots, [], colours)
    req = SliceRequest(plate, PROCESS, {}, slots, parts=parts)
    return info, run_slice(model, info, req, plan, tmp_path / "out")


def _moved(p, dx=0.0, dy=0.0):
    m = list(p.transform)
    m[12] += dx
    m[13] += dy
    return {"id": p.id, "include": True, "transform": m}


@real
def test_plate3_keeps_all_parts(tmp_path):
    # slicing plate 3 of the Pasta file directly drops the noodles near the left edge
    info, res = _slice_real(PASTA, tmp_path, 3, {2: 0})
    parts, _ = plate_parts(PASTA, info, 3)
    assert len(parts) == 12
    foot = [[p.bbox[0], p.bbox[1], p.bbox[3], p.bbox[4]] for p in parts]
    assert edits.missing_parts(_pts(res), foot, [p.name for p in parts]) == []   # every footprint has extrusion
    assert edits.extents_match(_pts(res), foot)


@real
def test_unedited_single_plate_matches_part_bboxes(tmp_path):
    info, res = _slice_real(SOAP, tmp_path, 1, {1: 0, 2: 1})
    parts, _ = plate_parts(SOAP, info, 1)
    foot = [[p.bbox[0], p.bbox[1], p.bbox[3], p.bbox[4]] for p in parts]   # editor frame, no SHIFT
    assert edits.extents_match(_pts(res), foot, tol=1.0)
    assert not res["layout_changed"]


@real
def test_moved_part_slices_where_placed(tmp_path):
    info = read_3mf(SOAP)
    parts, _ = plate_parts(SOAP, info, 1)
    base = edits.validate_parts([_moved(p) for p in parts])
    _, r0 = _slice_real(SOAP, tmp_path / "a", 1, {1: 0, 2: 1}, base)
    right = max(parts, key=lambda p: p.bbox[3])
    moved = edits.validate_parts([_moved(p, 20 if p.id == right.id else 0) for p in parts])
    _, r1 = _slice_real(SOAP, tmp_path / "b", 1, {1: 0, 2: 1}, moved)
    a, b = _pts(r0), _pts(r1)
    assert b[:, 0].max() - a[:, 0].max() == pytest.approx(20, abs=1.0)
    assert b[:, 0].min() == pytest.approx(a[:, 0].min(), abs=1.0)
    assert not r1["layout_changed"]


@real
def test_skipped_part_slices_without_it_and_without_its_colour(tmp_path):
    info = read_3mf(SOAP)
    parts, _ = plate_parts(SOAP, info, 1)
    inlay = next(p for p in parts if p.colours == [2])
    req = edits.validate_parts([{"id": p.id, "include": p.id != inlay.id} for p in parts])
    _, res = _slice_real(SOAP, tmp_path, 1, {1: 0}, req, colours=[1])
    assert len(res["filament_g_per_tool"]) == 1 and res["tool_changes"] == 0


@real
def test_mirrored_painted_part_keeps_colours(tmp_path):
    from printhub.library.slicing import ToolPlan
    info = read_3mf(PASTA)
    parts, _ = plate_parts(PASTA, info, 3)
    n = parts[0]
    cx = (n.bbox[0] + n.bbox[3]) / 2
    m = list(n.transform)
    for i in (0, 4, 8, 12):          # mirror in world x about the part's bbox centre: R' = R*E, t' = t*E + 2cx
        m[i] = -m[i]
    m[12] += 2 * cx
    req = edits.validate_parts([{"id": n.id, "include": True, "transform": m}])
    # one tool per file colour: painting lost would show as tool 1 instead of tool 2
    plan = ToolPlan({1: 1, 2: 2, 3: 3}, [0, 1, 2], ["Elegoo PLA @ECC2"] * 3, ["#21FF06", "#FFFFFF", "#B3B3B3"], {2}, {})
    run = SliceRequest(3, PROCESS, {}, {2: 1}, parts=req)
    res = run_slice(PASTA, info, run, plan, tmp_path / "out")
    assert res["filament_g_per_tool"][1] > 0 and res["filament_g_per_tool"][0] == 0


@real
def test_arrange_plate_returns_on_bed_positions(tmp_path):
    info = read_3mf(SOAP)
    parts, _ = plate_parts(SOAP, info, 1)
    req = edits.validate_parts([_moved(p) for p in parts])
    out = edits.arrange_plate(SOAP, info, 1, req)
    assert [p["id"] for p in out] == [p.id for p in parts]
    boxes = []
    for p, o in zip(parts, out):
        dx, dy = o["transform"][12] - p.transform[12], o["transform"][13] - p.transform[13]
        boxes.append([p.bbox[0] + dx, p.bbox[1] + dy, p.bbox[3] + dx, p.bbox[4] + dy])
    for b in boxes:
        assert b[0] >= 0 and b[1] >= 0 and b[2] <= 256 and b[3] <= 256
        assert b[2] <= 246 or b[1] >= 20      # not in the no-print corner
    # the arranged layout slices where it says, no fallback
    _, res = _slice_real(SOAP, tmp_path, 1, {1: 0, 2: 1}, edits.validate_parts(out))
    assert not res["layout_changed"]


# ------------------------------------------------------------ arrange route and nudge

from test_api_library import env, upload  # noqa: E402,F401  (the logged-in app fixture)


def test_nudge_moves_a_part_out_of_the_no_print_corner():
    assert edits._nudge([100, 100, 120, 120]) == (0.0, 0.0)
    dx, dy = edits._nudge([240, 5, 254, 15])
    foot = [240 + dx, 5 + dy, 254 + dx, 15 + dy]
    assert foot[2] <= 246 or foot[1] >= 20 and 0 <= foot[0] and foot[3] <= 256


def test_arrange_route_validates_and_returns_parts(env, monkeypatch):
    app, c, tmp = env
    mid = upload(c, tmp).json()["model"]["id"]
    url = f"/api/library/models/{mid}/plates/1/arrange"
    seen = []

    def fake(source, info, plate, parts, **kw):
        seen.append((plate, parts))
        return [{**p, "transform": matrix(30, 40)} for p in parts]

    monkeypatch.setattr(edits, "arrange_plate", fake)
    r = c.post(url, json={"parts": [{"id": "1#0", "include": True}]})
    assert r.status_code == 200 and r.json()["parts"][0]["transform"] == matrix(30, 40)
    assert seen[0][0] == 1
    assert c.post(url, json={"parts": [{"id": "9#0", "include": True}]}).status_code == 400
    r = c.post(url, json={"parts": [{"id": "1#0", "include": False}]})
    assert r.status_code == 400 and "Include at least one part" in r.json()["detail"]
    assert c.post(f"/api/library/models/{mid}/plates/9/arrange", json={"parts": []}).status_code == 404
    assert c.post("/api/library/models/nope/plates/1/arrange", json={"parts": []}).status_code == 404
    assert c.post(url, json={}).status_code == 422


@real
def test_arrange_route_returns_on_bed_positions(env):
    app, c, tmp = env
    r = c.post("/api/library/upload", files={"file": ("soap.3mf", SOAP.read_bytes())})
    assert r.status_code == 200, r.text
    mid = r.json()["model"]["id"]
    parts, _ = plate_parts(SOAP, read_3mf(SOAP), 1)
    r = c.post(f"/api/library/models/{mid}/plates/1/arrange",
               json={"parts": [{"id": p.id, "include": True, "transform": p.transform} for p in parts]})
    assert r.status_code == 200, r.text
    out = r.json()["parts"]
    assert [p["id"] for p in out] == [p.id for p in parts]
    for p, o in zip(parts, out):
        dx, dy = o["transform"][12] - p.transform[12], o["transform"][13] - p.transform[13]
        assert 0 <= p.bbox[0] + dx and p.bbox[3] + dx <= 256 and 0 <= p.bbox[1] + dy and p.bbox[4] + dy <= 256


# ------------------------------------------------------------ copies (Phase 8a)

def test_copy_ids_are_accepted_for_plate_objects_only():
    valid = {"1#0", "2#0"}
    ok = edits.validate_parts([{"id": "1#0"}, {"id": "1#1"}, {"id": "1#7"}, {"id": "2#3"}], valid)
    assert [p["id"] for p in ok] == ["1#0", "1#1", "1#7", "2#3"]
    for bad in ("9#1", "1#50", "x#1", "1"):
        with pytest.raises(ValueError):
            edits.validate_parts([{"id": "1#0"}, {"id": bad}], valid)
    with pytest.raises(ValueError):
        edits.validate_parts([{"id": "1#0"}] + [{"id": f"1#{k}"} for k in range(1, 50)] * 5, valid)


def test_apply_edits_adds_copies_as_build_items_and_instances(tmp_path):
    src, info, ex = stripped_and_extracted(tmp_path, 1)
    out = tmp_path / "e.3mf"
    foot = edits.apply_edits(ex, out, info, 1, [
        {"id": "1#0", "include": True, "transform": matrix(60, 60)},
        {"id": "1#1", "include": True, "transform": matrix(100, 60)},
        {"id": "1#2", "include": True, "transform": matrix(140, 60)},
        {"id": "2#0", "include": True, "transform": matrix(60, 120)}])
    items, ms = items_of(out)
    assert [o for o, _ in items] == ["1", "1", "1", "2"] or sorted(o for o, _ in items) == ["1", "1", "1", "2"]
    xs = sorted(round(t[9] + SHIFT[0]) for o, t in items if o == "1")
    assert xs == [60, 100, 140]
    assert sorted(i for i in instances(ms) if i[0] == "1") == [("1", "0"), ("1", "1"), ("1", "2")]
    assert len(foot) == 4
    assert sorted(json.loads(zipfile.ZipFile(out).read(edits.SIDECAR))["ids"]) == ["1#0", "1#1", "1#2", "2#0"]
    assert not list(tmp_path.glob("*.copies.3mf"))


def test_skipped_copy_is_not_created_and_unlisted_object_untouched(tmp_path):
    src, info, ex = stripped_and_extracted(tmp_path, 1)
    out = tmp_path / "e.3mf"
    edits.apply_edits(ex, out, info, 1, [{"id": "1#0", "include": True}, {"id": "1#1", "include": False}])
    items, ms = items_of(out)
    assert sorted(o for o, _ in items) == ["1", "2"]
    with pytest.raises(ValueError):
        edits.apply_edits(ex, out, info, 1, [{"id": "7#1", "include": True}])


def test_copies_slice_through_the_worker_and_change_the_reuse_key(tmp_path, monkeypatch):
    src, info, ex = stripped_and_extracted(tmp_path, 1)
    parts = [{"id": "1#0", "include": True, "transform": matrix(60, 60)},
             {"id": "1#1", "include": True, "transform": matrix(120, 60)}]
    cli = FakeCli(tmp_path, [[60, 60, 70, 70], [120, 60, 130, 70], [90, 60, 100, 70]], grams=(1.0, 2.0))
    monkeypatch.setattr(orca, "slice_multicolor", cli)
    req = SliceRequest(1, PROCESS, {}, {1: 0, 2: 1}, parts=edits.validate_parts(parts + [{"id": "2#0", "include": True}]))
    r = run_slice(src, info, req, _plan(info, 1), tmp_path / "out")
    items, _ = items_of(cli.calls[0]["model"])
    assert sorted(o for o, _ in items) == ["1", "1", "2"] and r["filament_g"]


CUBE = Path(__file__).resolve().parents[2] / "test-models" / "cube20.stl"
real_cube = pytest.mark.skipif(not (_have_orca() and CUBE.is_file()), reason="needs OrcaSlicer and test-models/cube20.stl")


def _cube_plate(tmp_path):
    from printhub.library.parts import stl_to_3mf
    src = stl_to_3mf(CUBE, tmp_path / "cube.3mf")
    info = read_3mf(src)
    (p,), _ = plate_parts(src, info, 1)
    return src, info, p


def _scaled(p, k, f=1.0, x=0.0):
    m = list(p.transform)
    m[0] *= f; m[5] *= f; m[10] *= f
    m[12] += x
    return {"id": f"1#{k}", "include": True, "transform": m}


@real_cube
def test_real_arrange_places_copies_on_the_bed(tmp_path):
    src, info, p = _cube_plate(tmp_path)
    req = edits.validate_parts([_scaled(p, k) for k in range(8)])
    out = edits.arrange_plate(src, info, 1, req)
    assert len(out) == 8 and not any(o.get("unplaced") for o in out)
    spots = {(round(o["transform"][12]), round(o["transform"][13])) for o in out}
    assert len(spots) == 8      # no two copies on the same spot


@real_cube
def test_real_arrange_reports_what_does_not_fit(tmp_path):
    src, info, p = _cube_plate(tmp_path)
    req = edits.validate_parts([_scaled(p, k, f=4.0) for k in range(20)])    # 80 mm cubes
    out = edits.arrange_plate(src, info, 1, req)
    placed = [o for o in out if not o.get("unplaced")]
    assert 1 <= len(placed) < 20
    assert all(o["include"] is False for o in out if o.get("unplaced"))


@real_cube
def test_real_slice_of_copies_prints_all_of_them(tmp_path):
    src, info, p = _cube_plate(tmp_path)
    one = _slice_real(src, tmp_path / "a", 1, {1: 0}, edits.validate_parts([_scaled(p, 0, x=-30)]))[1]
    parts = edits.validate_parts([_scaled(p, 0, x=-30), _scaled(p, 1, x=30), _scaled(p, 2, x=60, f=1.0)])
    parts[2]["transform"][13] += 50
    _, three = _slice_real(src, tmp_path / "b", 1, {1: 0}, parts)
    assert float(three["filament_g"]) == pytest.approx(3 * float(one["filament_g"]), rel=0.15)    # grams come from the real slice
    assert not three["layout_changed"]


def test_arrange_route_accepts_copies(env, monkeypatch):
    app, c, tmp = env
    mid = upload(c, tmp).json()["model"]["id"]
    seen = []

    def fake(source, info, plate, parts, **kw):
        seen.append([p["id"] for p in parts])
        return [{**p, "include": False, "unplaced": True} if p["id"] == "1#2" else p for p in parts]

    monkeypatch.setattr(edits, "arrange_plate", fake)
    r = c.post(f"/api/library/models/{mid}/plates/1/arrange",
               json={"parts": [{"id": f"1#{k}", "include": True} for k in range(3)]})
    assert r.status_code == 200 and seen == [["1#0", "1#1", "1#2"]] and r.json()["unplaced"] == ["1#2"]
    assert c.post(f"/api/library/models/{mid}/plates/1/arrange", json={"parts": [{"id": "9#1", "include": True}]}).status_code == 400


# ------------------------------------------------------------ add another model to the plate (Phase 8b)

CONE = Path(__file__).resolve().parents[2] / "test-models" / "bar40x10.stl"
MID = "0123456789ab"


def _added(tmp_path, stl=None):
    from printhub.library.threemf import read_stl
    stl = stl or CONE
    return {MID: edits.AddedModel(stl, read_stl(stl), "cone")}


def test_added_ids_are_validated_by_shape_and_colour_is_kept():
    ok = edits.validate_parts([{"id": "1#0"}, {"id": f"+{MID}#0", "colour": 2}, {"id": f"+{MID}#1"}], {"1#0"})
    assert ok[1]["colour"] == 2 and "colour" not in ok[0]
    for bad in ("+zz#0", f"+{MID}", f"+{MID}#99", "+0123456789abc#0"):
        with pytest.raises(ValueError):
            edits.validate_parts([{"id": "1#0"}, {"id": bad}], {"1#0"})
    with pytest.raises(ValueError):
        edits.validate_parts([{"id": f"+{MID}#0", "colour": 0}])


def test_flatten_model_is_one_centred_mesh_and_multicolour_is_refused(tmp_path):
    from printhub.library.parts import MULTICOLOUR, flatten_model
    from printhub.library.threemf import read_stl
    f = flatten_model(CONE, read_stl(CONE))
    lo, hi = f.verts.min(axis=0), f.verts.max(axis=0)
    assert lo[2] == pytest.approx(0) and (lo[0] + hi[0]) / 2 == pytest.approx(0) and (lo[1] + hi[1]) / 2 == pytest.approx(0)
    src = three_plate(tmp_path)          # plate 1 holds a red and a green object
    with pytest.raises(ValueError, match=MULTICOLOUR):
        flatten_model(src, read_3mf(src))


def test_apply_edits_adds_another_model_with_its_own_extruder(tmp_path):
    src, info, ex = stripped_and_extracted(tmp_path, 1)
    out = tmp_path / "e.3mf"
    foot = edits.apply_edits(ex, out, info, 1, [
        {"id": "1#0", "include": True},
        {"id": f"+{MID}#0", "include": True, "transform": matrix(150, 150), "colour": 2},
        {"id": f"+{MID}#1", "include": True, "transform": matrix(200, 150), "colour": 2}],
        _added(tmp_path), extruder_map={1: 1, 2: 2})
    items, ms = items_of(out)
    assert sorted(o for o, _ in items) == ["1", "2", "7", "7"] and len(foot) == 3
    assert sorted(i for i in instances(ms) if i[0] == "7") == [("7", "0"), ("7", "1")]
    assert re.search(r'<object id="7"><metadata key="name" value="cone"\s*/><metadata key="extruder" value="2"', ms)
    assert foot[1][0] == pytest.approx(150 - (foot[1][2] - foot[1][0]) / 2 - 0, abs=60)    # the part stands where it was put
    with pytest.raises(ValueError, match="unknown model"):
        edits.apply_edits(ex, out, info, 1, [{"id": f"+{MID}#0", "include": True}], {})
    assert not list(tmp_path.glob("*.models.3mf")) and not list(tmp_path.glob("*.copies.3mf"))


def test_resolve_added_explains_what_is_wrong(tmp_path):
    from printhub.library.threemf import read_stl

    class Lib:
        def __init__(self, m, info): self.m, self.i = m, info
        def get(self, mid): return self.m
        def info(self, m): return self.i
        def source_path(self, m): return CONE

    parts = edits.validate_parts([{"id": f"+{MID}#0", "include": True}])
    ok = Lib({"status": "ready", "name": "Cone"}, read_stl(CONE))
    assert edits.resolve_added(ok, parts)[MID].name == "Cone"
    with pytest.raises(ValueError, match="no longer in the library"):
        edits.resolve_added(Lib(None, None), parts)
    with pytest.raises(ValueError, match="not ready"):
        edits.resolve_added(Lib({"status": "reading", "name": "Cone"}, None), parts)
    src = three_plate(tmp_path)
    with pytest.raises(ValueError, match="multicolour models cannot be combined yet"):
        edits.resolve_added(Lib({"status": "ready", "name": "x"}, read_3mf(src)), parts)
    assert edits.resolve_added(ok, edits.validate_parts([{"id": f"+{MID}#0", "include": False}])) == {}


@real_cube
def test_real_cube_plus_cone_slices_both_and_arranges(tmp_path):
    src, info, p = _cube_plate(tmp_path)
    added = _added(tmp_path)
    parts = edits.validate_parts([
        {"id": "1#0", "include": True, "transform": _scaled(p, 0, x=-50)["transform"]},
        {"id": f"+{MID}#0", "include": True}, {"id": f"+{MID}#1", "include": True}])
    out = edits.arrange_plate(src, info, 1, parts, added=added)
    assert len(out) == 3 and not any(o.get("unplaced") for o in out)
    req = SliceRequest(1, PROCESS, {}, {1: 0}, parts=edits.validate_parts(out))
    req.added = added
    plan = plan_tools(info, info.plate(1), {1: 0}, [], [1])
    res = run_slice(src, info, req, plan, tmp_path / "out")
    assert not res["layout_changed"] and float(res["filament_g"]) > 0
    one = _slice_real(src, tmp_path / "one", 1, {1: 0}, edits.validate_parts([{"id": "1#0", "include": True}]))[1]
    assert float(res["filament_g"]) > float(one["filament_g"]) * 1.5      # the cones add real filament


def test_flat_route_serves_one_part_and_refuses_multicolour(env):
    import gzip, struct
    app, c, tmp = env
    r = c.post("/api/library/upload", files={"file": ("bar.stl", CONE.read_bytes())})
    mid = r.json()["model"]["id"]
    g = c.get(f"/api/library/models/{mid}/flat")
    assert g.status_code == 200
    raw = gzip.decompress(g.content)
    head = json.loads(raw[4:4 + struct.unpack("<I", raw[:4])[0]])
    assert len(head["parts"]) == 1 and head["parts"][0]["name"] and head["parts"][0]["bbox"][5] == pytest.approx(8, abs=0.1)
    multi = three_plate(tmp)
    two = c.post("/api/library/upload", files={"file": ("two.3mf", multi.read_bytes())}).json()["model"]["id"]
    r = c.get(f"/api/library/models/{two}/flat")
    assert r.status_code == 422 and "multicolour models cannot be combined yet" in r.json()["detail"]
    assert c.get("/api/library/models/nope/flat").status_code == 404


def test_arrange_and_slice_resolve_added_models(env, monkeypatch):
    app, c, tmp = env
    host = upload(c, tmp).json()["model"]["id"]
    bar = c.post("/api/library/upload", files={"file": ("bar.stl", CONE.read_bytes())}).json()["model"]["id"]
    seen = []

    def fake(source, info, plate, parts, added=None, **kw):
        seen.append(sorted(added))
        return parts

    monkeypatch.setattr(edits, "arrange_plate", fake)
    url = f"/api/library/models/{host}/plates/1/arrange"
    body = {"parts": [{"id": "1#0", "include": True}, {"id": f"+{bar}#0", "include": True}]}
    assert c.post(url, json=body).status_code == 200 and seen == [[bar]]
    r = c.post(url, json={"parts": [{"id": "1#0", "include": True}, {"id": "+aaaaaaaaaaaa#0", "include": True}]})
    assert r.status_code == 400 and "no longer in the library" in r.json()["detail"]


def test_added_model_brings_its_chosen_colour_into_the_plan(tmp_path):
    from printhub.library.worker import SliceWorker
    src = three_plate(tmp_path)
    info = read_3mf(src)
    mk = lambda parts: SliceRequest(1, PROCESS, {}, {1: 0, 2: 1}, parts=edits.validate_parts(parts))
    own = [{"id": "1#0", "include": True}, {"id": "2#0", "include": False}]
    assert SliceWorker._included_colours(src, info, mk(own)) == [1]
    assert SliceWorker._included_colours(src, info, mk(own + [{"id": f"+{MID}#0", "include": True, "colour": 2}])) == [1, 2]
    assert SliceWorker._included_colours(src, info, mk(own + [{"id": f"+{MID}#0", "include": True}])) == [1]
    assert SliceWorker._included_colours(src, info, mk(own + [{"id": f"+{MID}#0", "include": False, "colour": 2}])) == [1]
