import json
import zipfile

from painted import tee_3mf

from printhub.library.designer import designer_overrides
from printhub.library.presets import validate_setup


def threemf(tmp_path, **settings):
    path = tmp_path / "m.3mf"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Metadata/project_settings.config", json.dumps(settings))
    return path


def test_takes_what_the_designer_changed_and_not_their_printer_settings(tmp_path):
    # values from the PS5 Controller Stand 3MF
    got = designer_overrides(threemf(
        tmp_path, nozzle_diameter=["0.4"], layer_height="0.2", enable_support="1", support_type="tree(auto)",
        support_style="tree_strong", support_critical_regions_only="1", wall_loops="3", sparse_infill_density="7%",
        sparse_infill_pattern="gyroid", brim_type="outer_only", outer_wall_speed=["220"], top_shell_layers="9",
        different_settings_to_system=["brim_type;enable_support;outer_wall_speed;sparse_infill_density;"
                                      "sparse_infill_pattern;support_critical_regions_only;support_style;wall_loops"]))
    assert got == {"layer_height": 0.2, "supports": True, "support_style": "trees", "support_coverage": "critical",
                   "wall_loops": 3, "sparse_infill_density": 7, "sparse_infill_pattern": "gyroid",
                   "brim_type": "outer_only"}  # no speed; top_shell_layers was not changed by the designer


def test_layer_height_is_skipped_for_another_nozzle_size(tmp_path):
    got = designer_overrides(threemf(tmp_path, nozzle_diameter=["0.6"], layer_height="0.3", wall_loops="2",
                                     different_settings_to_system=["wall_loops;layer_height"]))
    assert got == {"wall_loops": 2}


def test_unknown_or_out_of_range_values_are_dropped(tmp_path):
    got = designer_overrides(threemf(tmp_path, sparse_infill_pattern="zig-zag", wall_loops="99",
                                     seam_position="nonsense",
                                     different_settings_to_system=["sparse_infill_pattern;wall_loops;seam_position"]))
    assert got == {"sparse_infill_pattern": "zigzag"}


def test_support_settings_are_ignored_when_supports_are_off_or_painted_by_hand(tmp_path):
    off = threemf(tmp_path, enable_support="0", support_type="tree(auto)", support_threshold_angle="45",
                  different_settings_to_system=["support_type;support_threshold_angle"])
    assert designer_overrides(off) == {}
    painted = threemf(tmp_path, enable_support="1", support_type="tree(manual)",
                      different_settings_to_system=["enable_support;support_type"])
    assert designer_overrides(painted) == {}     # manual, but nothing is painted


def test_manual_supports_mean_only_where_painted(tmp_path):
    src = tee_3mf(tmp_path / "t.3mf")
    with zipfile.ZipFile(src) as z:
        files = {n: z.read(n) for n in z.namelist()}
    files["Metadata/project_settings.config"] = json.dumps({"enable_support": "1", "support_type": "tree(manual)", "support_critical_regions_only": "1",
        "different_settings_to_system": ["enable_support;support_type;support_critical_regions_only"]}).encode()
    with zipfile.ZipFile(src, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    assert designer_overrides(src) == {"supports": True, "support_style": "trees", "support_coverage": "painted"}


def test_without_a_change_list_only_the_basics_are_taken(tmp_path):
    got = designer_overrides(threemf(tmp_path, layer_height="0.16", wall_loops="4", sparse_infill_density="20%",
                                     top_shell_layers="9"))
    assert got == {"layer_height": 0.16, "wall_loops": 4, "sparse_infill_density": 20}


def test_not_a_3mf_gives_nothing(tmp_path):
    stl = tmp_path / "a.stl"
    stl.write_bytes(b"solid x")
    assert designer_overrides(stl) == {}


def test_setup_remembers_the_switch():
    assert validate_setup({"use_designer": False}) == {"use_designer": False}


def test_travel_and_infill_switches_stay_ours(tmp_path):
    keys = ("reduce_infill_retraction", "infill_combination", "reduce_crossing_wall")
    got = designer_overrides(threemf(tmp_path, wall_loops="2", **{k: "1" for k in keys},
                                     different_settings_to_system=[";".join(("wall_loops", *keys))]))
    assert got == {"wall_loops": 2}
