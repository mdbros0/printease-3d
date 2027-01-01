import json
import zipfile
from xml.etree import ElementTree as ET

import pytest
from threemf_build import Obj, Part, build_3mf

from printhub.library import strip
from printhub.library.part_settings import PartPlan
from printhub.library.strip import strip_3mf


def names(p): return set(zipfile.ZipFile(p).namelist())


def test_drops_bambu_settings_keeps_geometry_and_thumbnails(tmp_path):
    src = build_3mf(tmp_path / "s.3mf", [Obj(1, "A", 1, [Part(2)], settings={"outer_wall_speed": "300", "nozzle_temperature": "250", "fuzzy_skin": "all"})],
                    filaments=["#000000"], extra={"Metadata/custom_gcode_per_layer.xml": b"<x/>", "Metadata/filament_sequence.json": b"{}",
                                                  "Metadata/plate_1.png": b"png", "Metadata/plate_1.gcode": b"G1",
                                                  "Metadata/process_settings_1.config": b"{}", "Metadata/machine_settings_1.config": b"{}",
                                                  "Metadata/print_profile.config": b"{}", "Metadata/layer_heights_profile.txt": b"0;0.2"})
    out = strip_3mf(src, tmp_path / "o.3mf")
    n = names(out)
    assert "Metadata/project_settings.config" not in n and "Metadata/custom_gcode_per_layer.xml" not in n
    assert "Metadata/filament_sequence.json" not in n and "Metadata/plate_1.gcode" not in n
    for dropped in ("process_settings_1.config", "machine_settings_1.config", "print_profile.config", "layer_heights_profile.txt"):
        assert f"Metadata/{dropped}" not in n
    assert "Metadata/plate_1.png" in n
    ms = zipfile.ZipFile(out).read("Metadata/model_settings.config").decode()
    assert not any(k in ms for k in ("speed", "temperature", "fuzzy")) and 'key="extruder"' in ms


def test_plate_keys_trimmed(tmp_path):   # helper writes filament_maps, print_sequence, bed_type, nozzle_diameters on plates
    out = strip_3mf(build_3mf(tmp_path / "s.3mf", [Obj(1, "A", 1, [Part(2)])], plates=[[1]], filaments=["#000000"]), tmp_path / "o.3mf")
    ms = zipfile.ZipFile(out).read("Metadata/model_settings.config").decode()
    for k in ("filament_maps", "print_sequence", "bed_type", "nozzle_diameters"):
        assert k not in ms
    assert 'key="plater_id"' in ms and "model_instance" in ms


@pytest.mark.parametrize("app,expected", [("BambuStudio-02.07.01.57", "BambuStudio-02.00.00.00"), ("OrcaSlicer-2.3.0", "OrcaSlicer-2.3.0")])
def test_application_stamp(tmp_path, app, expected):
    out = strip_3mf(build_3mf(tmp_path / "s.3mf", [Obj(1, "A", 1, [Part(2)])], app=app, filaments=["#000000"]), tmp_path / "o.3mf")
    assert expected in zipfile.ZipFile(out).read("3D/3dmodel.model").decode()


def test_support_marks_and_negative_parts_kept_empty_modifier_removed(tmp_path):
    o = Obj(1, "A", 1, [Part(2), Part(3, subtype="support_enforcer"), Part(4, subtype="modifier_part"), Part(5, subtype="negative_part"), Part(6, subtype="support_blocker")])
    src = build_3mf(tmp_path / "s.3mf", [o], filaments=["#000000"])
    root = zipfile.ZipFile(strip_3mf(src, tmp_path / "o.3mf")).read("3D/3dmodel.model").decode()
    assert [f'objectid="{i}"' in root for i in (3, 4, 5, 6)] == [True, False, True, True]
    root = zipfile.ZipFile(strip_3mf(src, tmp_path / "off.3mf", keep_support_marks=False)).read("3D/3dmodel.model").decode()
    assert [f'objectid="{i}"' in root for i in (3, 4, 5, 6)] == [False, False, True, False]


def mesh(out): return zipfile.ZipFile(out).read("3D/Objects/object_1.model").decode()


def test_paint_supports_colour_and_seam_kept(tmp_path):
    o = Obj(1, "A", 1, [Part(2, paint=["8", "", "", ""], extra_attrs={"paint_supports": "4", "paint_seam": "8"})])
    src = build_3mf(tmp_path / "s.3mf", [o], filaments=["#000000"] * 2)
    m = mesh(strip_3mf(src, tmp_path / "o.3mf"))
    assert m.count('paint_supports="4"') == 4 and m.count('paint_seam="8"') == 4 and 'paint_color="8"' in m
    m = mesh(strip_3mf(src, tmp_path / "off.3mf", keep_support_marks=False))
    assert "paint_supports" not in m and m.count('paint_seam="8"') == 4 and 'paint_color="8"' in m


def test_prusa_painted_supports_go_when_switched_off(tmp_path):
    o = Obj(1, "A", 1, [Part(2, extra_attrs={"slic3rpe:custom_supports": "4"})])
    src = build_3mf(tmp_path / "p.3mf", [o], filaments=["#000000"], prusa=True)
    read = lambda p: zipfile.ZipFile(p).read("3D/3dmodel.model").decode()  # noqa: E731
    assert "custom_supports" in read(strip_3mf(src, tmp_path / "o.3mf"))
    assert "custom_supports" not in read(strip_3mf(src, tmp_path / "off.3mf", keep_support_marks=False))


def test_merge_rewrites_extruders_and_paint(tmp_path, monkeypatch):
    monkeypatch.setattr(strip, "CHUNK", 64)                  # forces tags across chunk boundaries
    o = Obj(1, "A", 2, [Part(2, paint=["8", "4", "", "8"])])
    out = strip_3mf(build_3mf(tmp_path / "s.3mf", [o], filaments=["#000000"] * 2), tmp_path / "o.3mf", extruder_map={1: 1, 2: 1})
    m = mesh(out)
    assert 'paint_color="8"' not in m and m.count('paint_color="4"') == 3
    ms = zipfile.ZipFile(out).read("Metadata/model_settings.config").decode()
    assert 'key="extruder" value="2"' not in ms


def test_prusa_merge_remaps_config_extruders_and_mmu_paint(tmp_path):
    o = Obj(1, "A", 5, [Part(2, extruder=5, paint=["8", "4", "", "8"]), Part(3)])
    src = build_3mf(tmp_path / "p.3mf", [o], filaments=["#000000"] * 5, prusa=True)
    out = strip_3mf(src, tmp_path / "o.3mf", extruder_map={2: 1, 5: 1})
    z = zipfile.ZipFile(out)
    cfg = z.read("Metadata/Slic3r_PE_model.config").decode()
    assert 'key="extruder" value="5"' not in cfg and cfg.count('key="extruder" value="1"') == 2
    root = z.read("3D/3dmodel.model").decode()
    assert 'slic3rpe:mmu_segmentation="8"' not in root and root.count('slic3rpe:mmu_segmentation="4"') == 3


# ---------------------------------------------------------------- settings of single parts

def conf(out) -> dict:
    """{"<object>" or "<object>/<part>": its settings} of a stripped file."""
    skip = {"name", "extruder"}
    got = {}
    for ob in ET.fromstring(zipfile.ZipFile(out).read("Metadata/model_settings.config")).findall("object"):
        for key, el in [(ob.get("id"), ob), *((f"{ob.get('id')}/{p.get('id')}", p) for p in ob.findall("part"))]:
            got[key] = {m.get("key"): m.get("value") for m in el.findall("metadata") if m.get("key") not in skip}
    return got


OWN = {"wall_loops": "5", "layer_height": "0.16", "brim_type": "outer_only", "brim_width": "3", "outer_wall_speed": "300"}


def test_allowed_part_settings_stay_and_the_rest_goes(tmp_path):
    src = build_3mf(tmp_path / "s.3mf", [Obj(1, "A", 1, [Part(2, settings={"sparse_infill_density": "40%", "gap_infill_speed": "9"})], OWN),
                                         Obj(5, "B", 1, [Part(6)])])
    assert conf(strip_3mf(src, tmp_path / "o.3mf")) == {
        "1": {"wall_loops": "5", "layer_height": "0.16", "brim_type": "outer_only", "brim_width": "3"}, "1/2": {"sparse_infill_density": "40%"}, "5": {}, "5/6": {}}


def test_part_settings_can_be_switched_off_or_edited(tmp_path):
    src = build_3mf(tmp_path / "s.3mf", [Obj(1, "A", 1, [Part(2, settings={"wall_loops": "2"})], OWN)])
    assert conf(strip_3mf(src, tmp_path / "off.3mf", plan=PartPlan(use=False))) == {"1": {}, "1/2": {}}
    edits = {"1": {"wall_loops": 7, "brim_type": None}}   # the edit also beats what the mesh inside says
    assert conf(strip_3mf(src, tmp_path / "e.3mf", plan=PartPlan(edits=edits))) == {"1": {"wall_loops": "7", "layer_height": "0.16", "brim_width": "3"}, "1/2": {}}


def test_part_supports_go_when_the_plate_has_supports_off(tmp_path):
    src = build_3mf(tmp_path / "s.3mf", [Obj(1, "A", 1, [Part(2)], {"enable_support": "1", "support_type": "tree(auto)", "wall_loops": "4"})])
    assert conf(strip_3mf(src, tmp_path / "on.3mf"))["1"] == {"enable_support": "1", "support_type": "tree(auto)", "support_style": "organic", "wall_loops": "4"}
    assert conf(strip_3mf(src, tmp_path / "off.3mf", plan=PartPlan(supports=False)))["1"] == {"wall_loops": "4"}


def test_a_layer_height_for_a_bigger_nozzle_is_not_kept(tmp_path):
    src = build_3mf(tmp_path / "s.3mf", [Obj(1, "A", 1, [Part(2)], {"layer_height": "0.3", "wall_loops": "4"})],
                    extra={"Metadata/project_settings.config": json.dumps({"nozzle_diameter": ["0.6"]}).encode()})
    assert conf(strip_3mf(src, tmp_path / "o.3mf"))["1"] == {"wall_loops": "4"}


def test_a_modifier_stays_only_with_a_setting_that_works_there(tmp_path):
    o = Obj(1, "A", 1, [Part(2), Part(3, extruder=2, subtype="modifier_part", settings={"sparse_infill_density": "80%", "outer_wall_speed": "50"}),
                        Part(4, subtype="modifier_part", settings={"layer_height": "0.1"}), Part(5, subtype="modifier_part", settings={"inner_wall_speed": "50"})])
    src = build_3mf(tmp_path / "s.3mf", [o])
    out = strip_3mf(src, tmp_path / "o.3mf")
    root = zipfile.ZipFile(out).read("3D/3dmodel.model").decode()
    assert [f'objectid="{i}"' in root for i in (2, 3, 4, 5)] == [True, True, False, False]
    assert conf(out) == {"1": {}, "1/2": {}, "1/3": {"sparse_infill_density": "80%"}}
    ms = zipfile.ZipFile(out).read("Metadata/model_settings.config").decode()
    assert 'value="2"' not in ms   # the area's own colour is not brought in: no slot was picked for it
    off = zipfile.ZipFile(strip_3mf(src, tmp_path / "off.3mf", plan=PartPlan(use=False))).read("3D/3dmodel.model").decode()
    assert 'objectid="3"' not in off


def test_height_ranges_and_painted_fuzzy_skin_never_reach_the_slicer(tmp_path):
    o = Obj(1, "A", 1, [Part(2, extra_attrs={"paint_fuzzy_skin": "4"})])
    out = strip_3mf(build_3mf(tmp_path / "s.3mf", [o], extra={"Metadata/layer_config_ranges.xml": b"<objects/>"}), tmp_path / "o.3mf")
    assert "Metadata/layer_config_ranges.xml" not in names(out) and "fuzzy" not in mesh(out)


def test_prusa_part_settings_are_removed(tmp_path):
    cfg = (b'<config><object id="1"><metadata type="object" key="name" value="a"/><metadata type="object" key="perimeter_speed" value="200"/>'
           b'<volume firstid="0" lastid="3"><metadata type="volume" key="extruder" value="1"/><metadata type="volume" key="layer_height" value="0.3"/></volume></object></config>')
    src = build_3mf(tmp_path / "p.3mf", [Obj(1, "a", 1, [Part(1)])], prusa=True, extra={"Metadata/Slic3r_PE_model.config": cfg})
    got = zipfile.ZipFile(strip_3mf(src, tmp_path / "o.3mf")).read("Metadata/Slic3r_PE_model.config").decode()
    assert "speed" not in got and "layer_height" not in got and 'key="extruder"' in got and 'key="name"' in got


@pytest.mark.parametrize("prusa", [False, True])
def test_an_edit_works_in_a_file_without_orca_settings(tmp_path, prusa):
    src = build_3mf(tmp_path / "s.3mf", [Obj(1, "A & B", 1, [Part(2)]), Obj(5, "B", 1, [Part(6)])], prusa=prusa, no_config=not prusa, app="Tinkercad")
    assert "Metadata/model_settings.config" not in names(strip_3mf(src, tmp_path / "o.3mf"))
    out = strip_3mf(src, tmp_path / "e.3mf", plan=PartPlan(edits={"1": {"wall_loops": 7}, "5": {"wall_loops": None}}))
    assert conf(out) == {"1": {"wall_loops": "7"}}
    assert "Metadata/model_settings.config" not in names(strip_3mf(src, tmp_path / "off.3mf", plan=PartPlan(use=False, edits={"1": {"wall_loops": 7}})))
