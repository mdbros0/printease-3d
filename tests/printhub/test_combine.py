import json
import re
import shutil
import zipfile

import pytest

from printhub.library import combine
from printhub.library.combine import CombineError, build_combined, union_filaments
from printhub.library.threemf import Filament, ModelInfo, Plate, read_3mf
from threemf_build import Obj, Part, build_3mf


def info(colours: list[str], plates: list[list[int]], types=None) -> ModelInfo:
    fil = [Filament(i, c, (types or {}).get(i, "PLA")) for i, c in enumerate(colours, 1)]
    pls = [Plate(n, f"Plate {n}", [], cs, [], None) for n, cs in enumerate(plates, 1)]
    return ModelInfo("bambu", "BambuStudio", fil, pls, True)


def test_union_shares_a_colour_whatever_its_case():
    a = info(["#ffffff", "#000000"], [[1], [2]])
    b = info(["#FFFFFF"], [[1]])
    fil, maps = union_filaments([(a, 1), (a, 2), (b, 1)])
    assert fil == [("#FFFFFF", "PLA"), ("#000000", "PLA")]
    assert maps == [{1: 1}, {2: 2}, {1: 1}]


def test_union_keeps_types_apart_and_refuses_more_than_four():
    a = info(["#FFFFFF", "#FFFFFF"], [[1, 2]], types={2: "PETG"})
    fil, _ = union_filaments([(a, 1)])
    assert fil == [("#FFFFFF", "PLA"), ("#FFFFFF", "PETG")]
    many = info(["#111111", "#222222", "#333333", "#444444", "#555555"], [[1, 2, 3], [4, 5]])
    with pytest.raises(CombineError, match="Needs 5 colours; CANVAS holds 4"):
        union_filaments([(many, 1), (many, 2)])


def _fake_arrange(drop=0):
    def arrange(model, vendor, machine, process, outdir, timeout=180, process_extra=None):
        outdir.mkdir(parents=True, exist_ok=True)
        dest = outdir / "arranged.3mf"
        if not drop:
            shutil.copy(model, dest)
            return dest
        with zipfile.ZipFile(model) as zi, zipfile.ZipFile(dest, "w") as zo:
            for n in zi.namelist():
                blob = zi.read(n)
                if n == "3D/3dmodel.model":
                    blob = re.sub(rb"<item [^>]*/>", b"", blob, count=drop)
                zo.writestr(n, blob)
        return dest
    return arrange


def _row(mid, name):
    return {"id": mid, "name": name}


def test_build_combines_two_plates_of_one_model(tmp_path, monkeypatch):
    monkeypatch.setattr(combine.orca, "arrange_3mf", _fake_arrange())
    src = build_3mf(tmp_path / "head.3mf", [Obj(1, "head", 1, [Part(1)]), Obj(2, "eye", 2, [Part(2)]), Obj(3, "line", 3, [Part(3)])],
                    plates=[[1], [2], [3]], filaments=["#FF0000", "#FFFFFF", "#000000"])
    i = read_3mf(src)
    row = _row("aaaaaaaaaaaa", "Head")
    out = build_combined([(row, src, i, 2), (row, src, i, 3)], "0.16 Display – PrintEase", tmp_path / "work")
    got = read_3mf(out)
    assert len(got.plates) == 1
    assert [(f.colour.upper(), f.type) for f in got.filaments] == [("#FFFFFF", "PLA"), ("#000000", "PLA")]
    assert sorted(got.plates[0].colours) == [1, 2]
    names = re.findall(rb'<item objectid="(\d+)"', zipfile.ZipFile(out).read("3D/3dmodel.model"))
    assert sorted(names) == [b"2", b"3"]


def test_another_models_plate_joins_as_one_colour_piece(tmp_path, monkeypatch):
    monkeypatch.setattr(combine.orca, "arrange_3mf", _fake_arrange())
    a = build_3mf(tmp_path / "a.3mf", [Obj(1, "rock", 1, [Part(1)])], filaments=["#808080"])
    b = build_3mf(tmp_path / "b.3mf", [Obj(1, "mala", 1, [Part(1)])], filaments=["#808080"])
    out = build_combined([(_row("aaaaaaaaaaaa", "Rock"), a, read_3mf(a), 1), (_row("bbbbbbbbbbbb", "Mala"), b, read_3mf(b), 1)],
                         "0.20 Balanced – PrintEase", tmp_path / "work")
    got = read_3mf(out)
    assert [f.colour.upper() for f in got.filaments] == ["#808080"]
    assert len(re.findall(rb"<item ", zipfile.ZipFile(out).read("3D/3dmodel.model"))) == 2


def test_a_multicolour_plate_of_a_second_model_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(combine.orca, "arrange_3mf", _fake_arrange())
    a = build_3mf(tmp_path / "a.3mf", [Obj(1, "rock", 1, [Part(1)])], filaments=["#808080"])
    b = build_3mf(tmp_path / "b.3mf", [Obj(1, "duo", 1, [Part(1, extruder=1), Part(2, extruder=2)])], filaments=["#FF0000", "#00FF00"])
    with pytest.raises(CombineError, match="Duo plate 1 has several colours"):
        build_combined([(_row("aaaaaaaaaaaa", "Rock"), a, read_3mf(a), 1), (_row("bbbbbbbbbbbb", "Duo"), b, read_3mf(b), 1)],
                       "0.20 Balanced – PrintEase", tmp_path / "work")


def test_what_arrange_leaves_off_means_it_does_not_fit(tmp_path, monkeypatch):
    monkeypatch.setattr(combine.orca, "arrange_3mf", _fake_arrange(drop=1))
    src = build_3mf(tmp_path / "m.3mf", [Obj(1, "a", 1, [Part(1)]), Obj(2, "b", 1, [Part(2)])], plates=[[1], [2]], filaments=["#FFFFFF"])
    i = read_3mf(src)
    row = _row("aaaaaaaaaaaa", "M")
    with pytest.raises(CombineError, match="Doesn't fit on one plate"):
        build_combined([(row, src, i, 1), (row, src, i, 2)], "0.20 Balanced – PrintEase", tmp_path / "work")


# ---------------------------------------------------------------- one object at a time
from printhub.library.combine import Limits, Piece, order_objects, place  # noqa: E402

CC2 = Limits(rod=36, radius=65, lid=90, bed=(256, 256), exclude=[(246, 0, 256, 20)])


def test_order_puts_colours_together_and_the_tallest_last():
    ps = [Piece(0, "eye a", 1, 10, 10, 3.3), Piece(1, "head", 3, 60, 60, 40), Piece(2, "line a", 2, 10, 10, 7.6),
          Piece(3, "eye b", 1, 10, 10, 3.3), Piece(4, "jaw", 3, 30, 30, 20)]
    got = order_objects(ps, CC2)
    assert [p.name for p in got] == ["eye a", "eye b", "line a", "jaw", "head"]


def test_only_the_last_object_may_reach_the_rod():
    ps = [Piece(0, "head", 1, 30, 30, 40), Piece(1, "tower", 2, 10, 10, 37)]
    with pytest.raises(CombineError, match="tower is 37 mm, only the last object may exceed 36 mm"):
        order_objects(ps, CC2)
    with pytest.raises(CombineError, match="taller than the 90 mm"):
        order_objects([Piece(0, "a", 1, 5, 5, 3), Piece(1, "spire", 2, 5, 5, 95)], CC2)


def test_place_keeps_the_clearance_and_avoids_the_corner():
    ps = [Piece(i, f"p{i}", 1, 20, 20, 5) for i in range(4)]
    spots = place(ps, CC2)
    boxes = [(x - 10, y - 10, x + 10, y + 10) for x, y in spots]
    for i, a in enumerate(boxes):
        assert 0 <= a[0] and a[2] <= 256 and 0 <= a[1] and a[3] <= 256
        assert not (a[2] > 246 and a[1] < 20)                       # not in the no-print corner
        for b in boxes[i + 1:]:
            gap = max(b[0] - a[2], a[0] - b[2], b[1] - a[3], a[1] - b[3])
            assert gap >= 65
    with pytest.raises(CombineError, match="Doesn't fit one at a time"):
        place([Piece(i, f"p{i}", 1, 60, 60, 5) for i in range(9)], CC2)


def test_build_one_at_a_time_from_one_colour_plates(tmp_path):
    src = build_3mf(tmp_path / "head.3mf", [Obj(1, "head", 1, [Part(1)]), Obj(2, "eye", 2, [Part(2)]), Obj(3, "line", 3, [Part(3)])],
                    plates=[[1], [2], [3]], filaments=["#FF0000", "#FFFFFF", "#000000"])
    i = read_3mf(src)
    row = _row("aaaaaaaaaaaa", "Head")
    out = build_combined([(row, src, i, 2), (row, src, i, 3)], "0.16 Display – PrintEase", tmp_path / "work", mode="object", limits=CC2)
    got = read_3mf(out)
    assert [(f.colour.upper()) for f in got.filaments] == ["#FFFFFF", "#000000"]
    assert sorted(got.plates[0].colours) == [1, 2]
    poses = [[float(v) for v in t.split()] for t in re.findall(rb'<item [^>]*transform="([^"]*)"', zipfile.ZipFile(out).read("3D/3dmodel.model"))]
    assert len(poses) == 2 and abs(poses[0][9] - poses[1][9]) + abs(poses[0][10] - poses[1][10]) >= 65


def test_one_at_a_time_needs_one_colour_plates(tmp_path):
    src = build_3mf(tmp_path / "duo.3mf", [Obj(1, "duo", 1, [Part(1, extruder=1), Part(2, extruder=2)]), Obj(2, "b", 1, [Part(3)])],
                    plates=[[1], [2]], filaments=["#FF0000", "#00FF00"])
    i = read_3mf(src)
    row = _row("aaaaaaaaaaaa", "Duo")
    with pytest.raises(CombineError, match="One at a time needs each plate to be one colour"):
        build_combined([(row, src, i, 1), (row, src, i, 2)], "P", tmp_path / "work", mode="object", limits=CC2)


def _with_designer(src):
    """The head file with the designer's own settings in its project settings (as Bambu Studio writes them)."""
    tmp = src.with_suffix(".tmp")
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(tmp, "w") as zo:
        for info in zi.infolist():
            data = zi.read(info.filename)
            if info.filename == combine.SETTINGS:
                ps = json.loads(data)
                ps.update({"sparse_infill_density": "10%", "enable_support": "1", "support_type": "tree(auto)",
                           "different_settings_to_system": ["sparse_infill_density;enable_support;support_type", "", ""]})
                data = json.dumps(ps).encode()
            zo.writestr(info, data)
    tmp.replace(src)
    return src


@pytest.mark.parametrize("mode", ["layers", "object"])
def test_the_designer_settings_come_along_as_the_designers(tmp_path, monkeypatch, mode):
    from printhub.library.designer import designer_overrides

    monkeypatch.setattr(combine.orca, "arrange_3mf", _fake_arrange())
    src = _with_designer(build_3mf(tmp_path / "head.3mf", [Obj(1, "head", 1, [Part(1)]), Obj(2, "eye", 2, [Part(2)]), Obj(3, "line", 3, [Part(3)])],
                                   plates=[[1], [2], [3]], filaments=["#FF0000", "#FFFFFF", "#000000"]))
    assert designer_overrides(src)["sparse_infill_density"] == 10
    i = read_3mf(src)
    row = _row("aaaaaaaaaaaa", "Head")
    out = build_combined([(row, src, i, 2), (row, src, i, 3)], "P", tmp_path / "work", mode=mode, limits=CC2)
    got = designer_overrides(out)
    assert got["sparse_infill_density"] == 10 and got["supports"] is True
    assert [f.colour.upper() for f in read_3mf(out).filaments] == ["#FFFFFF", "#000000"]


def test_has_small_part_looks_at_each_source_part(tmp_path):
    from printhub.library.combine import has_small_part
    from printhub.library.threemf import read_3mf
    from threemf_build import Obj, Part, build_3mf
    src = build_3mf(tmp_path / "s.3mf", [Obj(1, "eye", 1, [Part(1)])], filaments=["#FFFFFF"])   # 10 x 10 mm
    info = read_3mf(src)
    assert has_small_part([({"id": "m"}, src, info, 1)]) is True
    assert has_small_part([({"id": "m"}, tmp_path / "missing.3mf", info, 1)]) is False


def test_supports_widen_the_arrange_spacing(tmp_path, monkeypatch):
    # OrcaSlicer packs parts ~0.4 mm apart unless supports are in its settings; then tree supports of
    # neighbouring parts collide ("gcode path conflicts") and the slice fails
    seen = []
    inner = _fake_arrange()

    def arrange(model, vendor, machine, process, outdir, timeout=180, process_extra=None):
        seen.append(process_extra)
        return inner(model, vendor, machine, process, outdir)
    monkeypatch.setattr(combine.orca, "arrange_3mf", arrange)
    src = build_3mf(tmp_path / "g.3mf", [Obj(1, "a", 1, [Part(1)]), Obj(2, "b", 1, [Part(2)])], plates=[[1], [2]], filaments=["#000000"])
    i = read_3mf(src)
    row = _row("bbbbbbbbbbbb", "Gun")
    build_combined([(row, src, i, 1), (row, src, i, 2)], "P", tmp_path / "w1", supports=True)
    build_combined([(row, src, i, 1), (row, src, i, 2)], "P", tmp_path / "w2")
    assert seen == [{"enable_support": "1", "support_type": "tree(auto)"}, None]
