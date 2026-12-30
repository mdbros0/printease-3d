import zipfile

import pytest
from threemf_build import Obj, Part, build_3mf

from printhub.library import strip
from printhub.library.strip import strip_3mf


def names(p): return set(zipfile.ZipFile(p).namelist())


def test_drops_bambu_settings_keeps_geometry_and_thumbnails(tmp_path):
    src = build_3mf(tmp_path / "s.3mf", [Obj(1, "A", 1, [Part(2)], settings={"enable_support": "1", "brim_type": "outer_only"})],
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
    assert "enable_support" not in ms and "brim_type" not in ms and 'key="extruder"' in ms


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


def test_support_marks_and_negative_parts_kept_modifier_removed(tmp_path):
    o = Obj(1, "A", 1, [Part(2), Part(3, subtype="support_enforcer"), Part(4, subtype="modifier_part"), Part(5, subtype="negative_part"), Part(6, subtype="support_blocker")])
    src = build_3mf(tmp_path / "s.3mf", [o], filaments=["#000000"])
    root = zipfile.ZipFile(strip_3mf(src, tmp_path / "o.3mf")).read("3D/3dmodel.model").decode()
    assert [f'objectid="{i}"' in root for i in (3, 4, 5, 6)] == [True, False, True, True]
    root = zipfile.ZipFile(strip_3mf(src, tmp_path / "off.3mf", keep_support_marks=False)).read("3D/3dmodel.model").decode()
    assert [f'objectid="{i}"' in root for i in (3, 4, 5, 6)] == [False, False, True, False]


def mesh(out): return zipfile.ZipFile(out).read("3D/Objects/object_1.model").decode()


def test_paint_supports_and_colour_paint_kept_seam_removed(tmp_path):
    o = Obj(1, "A", 1, [Part(2, paint=["8", "", "", ""], extra_attrs={"paint_supports": "4", "paint_seam": "8"})])
    src = build_3mf(tmp_path / "s.3mf", [o], filaments=["#000000"] * 2)
    m = mesh(strip_3mf(src, tmp_path / "o.3mf"))
    assert m.count('paint_supports="4"') == 4 and "paint_seam" not in m and 'paint_color="8"' in m
    m = mesh(strip_3mf(src, tmp_path / "off.3mf", keep_support_marks=False))
    assert "paint_supports" not in m and "paint_seam" not in m and 'paint_color="8"' in m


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
