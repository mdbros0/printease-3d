"""Settings a designer gave single parts: what is kept, what is dropped, and how it is named."""
import json

import pytest
from threemf_build import Obj, Part, build_3mf

from printhub.library import part_settings as ps

ALL = {"layer_height": "0.16", "wall_loops": "4", "sparse_infill_density": "40%", "sparse_infill_pattern": "gyroid",
       "brim_type": "outer_only", "brim_width": "3", "top_shell_layers": "6", "bottom_shell_layers": "5", "seam_position": "back",
       "enable_support": "1", "support_type": "tree(auto)", "support_style": "tree_strong", "support_threshold_angle": "40"}
IDS = {"layer_height": 0.16, "wall_loops": 4, "sparse_infill_density": 40, "sparse_infill_pattern": "gyroid", "brim_type": "outer_only",
       "brim_width": 3.0, "top_shell_layers": 6, "bottom_shell_layers": 5, "seam_position": "back", "supports": True,
       "support_style": "trees", "support_threshold_angle": 40}


def project(**kw) -> dict[str, bytes]:
    return {"Metadata/project_settings.config": json.dumps({"filament_colour": ["#000000"], "filament_type": ["PLA"], **kw}).encode()}


def test_every_allowed_setting_is_read():
    assert ps.read(ALL) == (IDS, [])


def test_what_is_written_reads_back_the_same():
    assert ps.read(ps.write(IDS)) == (IDS, [])


@pytest.mark.parametrize("key", ["outer_wall_speed", "outer_wall_acceleration", "nozzle_temperature", "filament_flow_ratio", "print_flow_ratio",
                                 "retraction_length", "fuzzy_skin", "xy_hole_compensation", "print_sequence", "post_process", "layer_change_gcode"])
def test_nothing_else_is_taken(key):
    assert ps.read({key: "1", "wall_loops": "4"}) == ({"wall_loops": 4}, [key])


@pytest.mark.parametrize("key,bad", [("wall_loops", "99"), ("wall_loops", "x"), ("wall_loops", "inf"), ("layer_height", "nan"), ("layer_height", "0.6"),
                                     ("sparse_infill_density", "140%"), ("sparse_infill_pattern", "spaghetti"), ("brim_width", "-1"),
                                     ("seam_position", ""), ("enable_support", "maybe"), ("support_threshold_angle", "0")])
def test_a_bad_value_is_dropped_and_the_rest_kept(key, bad):
    assert ps.read({key: bad, "top_shell_layers": "6"}) == ({"top_shell_layers": 6}, [key])


def test_a_layer_height_for_another_nozzle_is_skipped():
    assert ps.read({"layer_height": "0.3", "wall_loops": "2"}, nozzle=0.6) == ({"wall_loops": 2}, ["layer_height"])


def test_painted_only_supports_keep_their_type():
    got, _ = ps.read({"enable_support": "1", "support_type": "normal(manual)", "support_style": "snug"})
    assert got == {"supports": True, "support_style": "snug", "support_coverage": "painted"}
    assert ps.write(got) == {"enable_support": "1", "support_type": "normal(manual)", "support_style": "snug"}


def test_supports_off_on_a_part_is_kept():
    assert ps.read({"enable_support": "0"}) == ({"supports": False}, [])
    assert ps.write({"supports": False}) == {"enable_support": "0"}


def test_inside_a_part_only_what_the_slicer_honours_there():
    got, dropped = ps.read(ALL, inside=True)
    assert got == {k: IDS[k] for k in ("wall_loops", "sparse_infill_density", "sparse_infill_pattern", "top_shell_layers", "bottom_shell_layers")}
    assert "layer_height" in dropped and "enable_support" in dropped and "seam_position" in dropped


# ---- edits
def test_edits_are_checked():
    assert ps.check_edits({"2": {"wall_loops": 5, "brim_type": None}, "+0123456789ab": {}}) == {"2": {"wall_loops": 5, "brim_type": None}}
    for bad in ([], {"2": 5}, {"x y": {"wall_loops": 1}}, {"2": {"wall_loops": 99}}, {"2": {"speed_pct": 100}}, {"2": {"outer_wall_speed": 5}}):
        with pytest.raises(ValueError):
            ps.check_edits(bad)


def test_plan_order_is_edit_then_file():
    plan = ps.PartPlan(edits={"2": {"wall_loops": 5, "brim_type": None}})
    assert plan.values("2", {"wall_loops": 3, "brim_type": "outer_only", "layer_height": 0.16}) == {"wall_loops": 5, "layer_height": 0.16}
    assert plan.values("3", {"wall_loops": 3}) == {"wall_loops": 3}


def test_plan_switched_off_has_no_values_at_all():
    assert ps.PartPlan(use=False, edits={"2": {"wall_loops": 5}}).values("2", {"wall_loops": 3}) == {}
    assert ps.PartPlan(skip={"2"}, edits={"2": {"wall_loops": 5}}).values("2", {"wall_loops": 3}) == {}


def test_supports_off_for_the_plate_wins_over_the_part():
    plan = ps.PartPlan(supports=False)
    assert plan.values("2", {**IDS, "support_coverage": "painted"}) == {k: v for k, v in IDS.items() if not k.startswith("support")}


def test_painted_only_turns_automatic_when_the_paint_is_left_out():
    v = {"supports": True, "support_style": "snug", "support_coverage": "painted"}
    assert ps.PartPlan(marks=False).values("2", v) == {"supports": True, "support_style": "snug"}


# ---- one plate of a file
def two_plates(tmp_path, **kw):
    objs = [Obj(1, "slide", 1, [Part(11)], {"wall_loops": "5", "outer_wall_speed": "300"}),
            Obj(2, "grip", 1, [Part(21), Part(22, subtype="modifier_part", settings={"sparse_infill_density": "80%", "layer_height": "0.1"})]),
            Obj(3, "plain", 1, [Part(31)]), Obj(4, "other plate", 1, [Part(41)], {"wall_loops": "2"})]
    return build_3mf(tmp_path / "m.3mf", objs, plates=[[1, 2, 3], [4]], **kw)


def test_the_parts_of_one_plate(tmp_path):
    got = ps.plate_part_settings(two_plates(tmp_path), 1)
    assert got == {"1": {"values": {"wall_loops": 5}, "areas": []},
                   "2": {"values": {}, "areas": [{"name": "part22", "kind": "modifier", "values": {"sparse_infill_density": 80}}]}}
    assert list(ps.plate_part_settings(two_plates(tmp_path), 2)) == ["4"]


def test_settings_on_the_only_mesh_count_as_the_parts_own(tmp_path):
    src = build_3mf(tmp_path / "m.3mf", [Obj(1, "a", 1, [Part(11, settings={"wall_loops": "6"})], {"wall_loops": "3"})], plates=[[1]])
    assert ps.plate_part_settings(src, 1) == {"1": {"values": {"wall_loops": 6}, "areas": []}}


def test_a_file_without_plates_has_all_its_parts_on_plate_1(tmp_path):
    src = build_3mf(tmp_path / "m.3mf", [Obj(1, "a", 1, [Part(11)], {"wall_loops": "3"})])
    assert list(ps.plate_part_settings(src, 1)) == ["1"]


def test_stl_prusa_and_damaged_files_have_none(tmp_path):
    stl = tmp_path / "a.stl"
    stl.write_bytes(b"solid")
    broken = build_3mf(tmp_path / "b.3mf", [Obj(1, "a", 1, [Part(1)])], extra={"Metadata/model_settings.config": b"<config"})
    prusa = build_3mf(tmp_path / "p.3mf", [Obj(1, "a", 1, [Part(1)])], prusa=True, app="PrusaSlicer-2.7")
    assert [ps.plate_part_settings(p, 1) for p in (stl, broken, prusa)] == [{}, {}, {}]


# ---- what was dropped, by name
def where(got):
    return {d["where"]: d["names"] for d in got}


def test_dropped_names_of_parts_and_modifiers(tmp_path):
    got = where(ps.dropped_settings(two_plates(tmp_path)))
    assert got == {"slide": ["Outer wall speed"], "grip › part22": ["Layer height"]}


def test_dropped_whole_model_settings(tmp_path):
    src = build_3mf(tmp_path / "m.3mf", [Obj(1, "a", 1, [Part(1)])], extra=project(
        layer_height="0.2", wall_loops="3", outer_wall_speed="200", fuzzy_skin="external", xy_hole_compensation="0.1", print_sequence="by object",
        different_settings_to_system=["wall_loops;outer_wall_speed;fuzzy_skin;xy_hole_compensation;print_sequence", "nozzle_temperature", ""]))
    assert where(ps.dropped_settings(src)) == {
        "Whole model": ["Outer wall speed", "Fuzzy skin", "Hole size compensation", "Print order"], "Filament and printer": ["Nozzle temperature"]}


def test_dropped_height_ranges_variable_height_fuzzy_paint_and_layer_gcode(tmp_path):
    src = build_3mf(tmp_path / "m.3mf", [Obj(1, "a", 1, [Part(1, extra_attrs={"paint_fuzzy_skin": "4"})])], extra={
        "Metadata/layer_config_ranges.xml": b'<objects><object id="1"><range min_z="0" max_z="5"><option opt_key="layer_height">0.1</option></range></object></objects>',
        "Metadata/layer_heights_profile.txt": b"object_id=1|0;0.2;5;0.1", "Metadata/custom_gcode_per_layer.xml": b'<custom_gcodes_per_layer><plate><layer top_z="3" type="1" gcode="M400"/></plate></custom_gcodes_per_layer>'})
    assert where(ps.dropped_settings(src))["Whole model"] == ["Height ranges", "Variable layer height", "Pauses and G-code at a layer", "Painted fuzzy skin"]


def test_another_nozzle_is_the_reason_given(tmp_path):
    src = build_3mf(tmp_path / "m.3mf", [Obj(1, "a", 1, [Part(1)], {"layer_height": "0.3"})],
                    extra=project(nozzle_diameter=["0.6"], layer_height="0.3"))
    assert where(ps.dropped_settings(src)) == {"Whole model": ["Layer height (for a 0.6 mm nozzle)"], "a": ["Layer height (for a 0.6 mm nozzle)"]}


def test_prusa_part_settings_are_named(tmp_path):
    cfg = (b'<config><object id="1"><metadata type="object" key="name" value="a"/><metadata type="object" key="perimeters" value="5"/>'
           b'<volume firstid="0" lastid="3"><metadata type="volume" key="volume_type" value="ModelPart"/><metadata type="volume" key="fill_density" value="50%"/></volume></object></config>')
    src = build_3mf(tmp_path / "p.3mf", [Obj(1, "a", 1, [Part(1)])], prusa=True, app="PrusaSlicer-2.7", extra={"Metadata/Slic3r_PE_model.config": cfg})
    assert where(ps.dropped_settings(src)) == {"a": ["Perimeters", "Fill density"]}


def test_nothing_dropped_is_an_empty_list(tmp_path):
    assert ps.dropped_settings(build_3mf(tmp_path / "m.3mf", [Obj(1, "a", 1, [Part(1)], {"wall_loops": "3"})])) == []


def test_a_modifier_that_only_changes_the_colour_is_named(tmp_path):
    src = build_3mf(tmp_path / "m.3mf", [Obj(1, "a", 1, [Part(1), Part(2, extruder=2, subtype="modifier_part")])])
    assert where(ps.dropped_settings(src)) == {"a › part2": ["Filament colour"]}
