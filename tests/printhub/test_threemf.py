from pathlib import Path

import pytest
from threemf_build import Obj, Part, build_3mf

from printhub.library.threemf import ModelInfo, ThreeMFError, read_3mf, read_model_file, read_stl

def test_colours_per_plate_from_parts_and_paint(tmp_path):
    a = Obj(1, "A", 1, [Part(2, paint=["8", "", "", ""])])          # paint 2 + unpainted -> {1, 2}
    b = Obj(3, "B", 3, [Part(4, paint=["4"] * 4)])                  # fully painted 1 -> {1}, own 3 unused
    info = read_3mf(build_3mf(tmp_path / "m.3mf", [a, b], plates=[[1], [3]], filaments=["#FF0000", "#00FF00", "#0000FF"]))
    assert [p.colours for p in info.plates] == [[1, 2], [1]]
    assert info.kind == "bambu" and info.colours_known


def test_parts_matched_by_id_not_position(tmp_path):     # model_settings lists parts in reverse order
    o = Obj(1, "A", 1, [Part(2, extruder=2), Part(3, extruder=3)])
    info = read_3mf(build_3mf(tmp_path / "m.3mf", [o], reverse_parts=True, filaments=["#000000"] * 3))
    assert info.plates[0].colours == [2, 3]


def test_modifier_parts_ignored(tmp_path):
    o = Obj(1, "A", 1, [Part(2), Part(3, extruder=4, subtype="support_enforcer")])
    assert read_3mf(build_3mf(tmp_path / "m.3mf", [o], filaments=["#000000"] * 4)).plates[0].colours == [1]


def test_part_extruder_zero_inherits(tmp_path):
    o = Obj(1, "A", 2, [Part(2, extruder=0)])
    assert read_3mf(build_3mf(tmp_path / "m.3mf", [o], filaments=["#000000"] * 2)).plates[0].colours == [2]


def test_root_model_from_rels(tmp_path):
    info = read_3mf(build_3mf(tmp_path / "m.3mf", [Obj(1, "A", 1, [Part(2)])], root="3D/3DModel.model"))
    assert info.plates[0].objects == ["A"]


def test_missing_colours_and_empty_plate(tmp_path):
    o = Obj(1, "A", 4, [Part(2)])
    info = read_3mf(build_3mf(tmp_path / "m.3mf", [o], plates=[[1], []], filaments=["#000000"] * 3))
    assert info.plates[0].missing_colours == [4]
    assert info.plates[1].objects == [] and info.plates[1].colours == []


def test_prusa_colours(tmp_path):
    o = Obj(1, "A", 2, [Part(2)])
    info = read_3mf(build_3mf(tmp_path / "m.3mf", [o], filaments=["#FF0000", "#00FF00"], prusa=True, app="PrusaSlicer-2.8.1"))
    assert info.kind == "prusa" and info.plates[0].colours == [2]
    assert [f.colour for f in info.filaments] == ["#FF0000", "#00FF00"]


def test_unknown_colours(tmp_path):    # no Bambu/Prusa config at all
    info = read_3mf(build_3mf(tmp_path / "m.3mf", [Obj(1, "A", 1, [Part(2)])], filaments=None, app="", no_config=True))
    assert not info.colours_known and info.plates[0].colours == [1] and info.kind == "plain"


def test_malformed_paint_raises(tmp_path):
    with pytest.raises(ThreeMFError, match="A"):
        read_3mf(build_3mf(tmp_path / "m.3mf", [Obj(1, "A", 1, [Part(2, paint=["Z"])])], filaments=["#000000"]))


def test_unknown_plate_is_an_error(tmp_path):
    info = read_3mf(build_3mf(tmp_path / "m.3mf", [Obj(1, "A", 1, [Part(2)])], filaments=["#000000"]))
    with pytest.raises(ThreeMFError):
        info.plate(9)


def test_json_roundtrip_and_stl(tmp_path):
    stl = tmp_path / "c.stl"; stl.write_text("solid c\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid c\n")
    info = read_stl(stl)
    assert info.kind == "stl" and info.plates[0].colours == [1]
    assert ModelInfo.from_json(info.to_json()) == info


def test_object_settings_thumbnails_and_designer(tmp_path):
    o = Obj(1, "A", 1, [Part(2)], settings={"enable_support": "1"})
    path = build_3mf(tmp_path / "m.3mf", [o], plates=[[1], [1]], filaments=["#112233"],
                     extra={"Metadata/plate_2.png": b"png"})
    info = read_3mf(path)
    assert info.object_settings == {"A": ["enable_support"]}
    assert [p.thumbnail for p in info.plates] == [None, "Metadata/plate_2.png"]
    assert info.designer == {"layer_height": "0.2"}
    assert info.filaments[0].colour == "#112233" and info.filaments[0].type == "PLA"


def test_single_plate_falls_back_to_thumbnail_png(tmp_path):
    path = build_3mf(tmp_path / "m.3mf", [Obj(1, "A", 1, [Part(2)])], filaments=["#000000"],
                     extra={"Metadata/thumbnail.png": b"png"})
    assert read_3mf(path).plates[0].thumbnail == "Metadata/thumbnail.png"


def test_read_model_file_dispatch(tmp_path):
    path = build_3mf(tmp_path / "m.3mf", [Obj(1, "A", 1, [Part(2)])], filaments=["#000000"])
    assert read_model_file(path)["plates"][0]["colours"] == [1]
    with pytest.raises(ThreeMFError):
        read_model_file(tmp_path / "x.obj")


def test_not_a_zip_is_an_error(tmp_path):
    bad = tmp_path / "bad.3mf"; bad.write_bytes(b"nope")
    with pytest.raises(ThreeMFError):
        read_3mf(bad)


SAMPLES = Path(__file__).resolve().parents[2] / "models" / "spike3mf"


def test_real_files_match_spike():
    pasta = list(SAMPLES.glob("Pasta+Playset_*.3mf"))
    unity = SAMPLES / "DS+UNITY+222+A1+OUT.3mf"
    if not pasta or not unity.exists():
        pytest.skip("sample 3MFs not present")
    pasta = [p for p in pasta if ".stripped" not in p.name][0]
    info = read_3mf(pasta)
    assert info.kind == "bambu" and len(info.plates) == 5
    assert all(p.colours and set(p.colours) <= {1, 2, 3} for p in info.plates)
    info = read_3mf(unity)
    assert len(info.plates) == 4
    assert all(p.colours and max(p.colours) <= 4 for p in info.plates)
