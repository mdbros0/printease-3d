import pytest

from orcaslicer_mcp import orca
from printhub.library.settings_spec import SPEC, normalize, preset_values, spec_json, to_orca
from printhub.library.slicing import SliceRequest

DEFAULT_PROCESS = "0.20 Balanced – PrintEase"

P = "0.20 Balanced – PrintEase"


def test_legacy_keys_map():
    assert normalize({"infill_pct": 15, "walls": 3, "supports": "tree", "brim": True}) == {
        "sparse_infill_density": 15, "wall_loops": 3, "supports": True, "support_style": "trees",
        "brim_type": "auto_brim"}
    assert normalize({"supports": "off", "brim": False}) == {"supports": False, "brim_type": "no_brim"}
    assert normalize({"supports": "normal"}) == {"supports": True, "support_style": "grid"}


def test_rejects_unknown_and_out_of_range():
    for bad in ({"nope": 1}, {"layer_height": 0.5}, {"wall_loops": True}, {"sparse_infill_pattern": "zig-zag"},
                {"supports": "maybe"}, {"speed_pct": 200}, {"supports": 1}, {"brim": 1}):
        with pytest.raises(ValueError):
            normalize(bad)


def test_valid_choices_accepted():
    ok = {"sparse_infill_pattern": "zigzag", "ironing_type": "no ironing", "seam_position": "aligned_back",
          "brim_type": "brim_ears", "wall_generator": "arachne", "support_material": 2, "speed_pct": 80}
    assert normalize(ok) == {**ok, "support_material": "2"}


def test_to_orca_supports_trees():
    o = to_orca({"supports": True, "support_style": "trees"}, P)
    assert o["enable_support"] == "1" and o["support_type"] == "tree(auto)" and o["support_style"] == "organic"
    assert to_orca({"supports": True, "support_style": "grid"}, P)["support_type"] == "normal(auto)"   # Grid still there


def test_support_material_and_off():
    o = to_orca({"supports": True, "support_style": "snug", "support_material": "3"}, P, support_tool=2)
    assert o["support_filament"] == o["support_interface_filament"] == "2" and o["support_style"] == "snug"
    assert to_orca({"supports": False, "support_style": "grid", "support_material": "2"}, P) == {"enable_support": "0"}
    assert "support_filament" not in to_orca({"support_material": "model"}, P)


def test_speed_pct_scales_preset():
    preset = orca.resolve_profile(orca.profiles_root(orca.find_exe()), "Elegoo", "process", P)
    o = to_orca({"speed_pct": 50}, P)
    assert o["outer_wall_speed"] == f"{float(preset['outer_wall_speed']) / 2:g}"
    assert set(o) == {"outer_wall_speed", "inner_wall_speed", "sparse_infill_speed", "internal_solid_infill_speed",
                      "top_surface_speed", "gap_infill_speed"}


def test_preset_values_cover_spec():
    assert {s.id for s in SPEC} <= set(preset_values(DEFAULT_PROCESS))
    assert normalize(preset_values(DEFAULT_PROCESS)) == preset_values(DEFAULT_PROCESS)


def test_spec_json_shape():
    d = spec_json()
    assert d["groups"][0] == ["quality", "Quality"] and len(d["settings"]) == len(SPEC)


def test_slice_request_accepts_new_and_old_keys():
    r = SliceRequest.from_json({"overrides": {"walls": 2, "ironing_type": "topmost"}})
    assert r.overrides == {"wall_loops": 2, "ironing_type": "topmost"} and r.bed_level is True and r.parts is None


def test_slice_request_parts_and_bed_level():
    r = SliceRequest.from_json({"parts": [{"id": "1#0", "include": False}], "bed_level": True})
    assert r.parts == [{"id": "1#0", "include": False, "transform": None}] and r.bed_level is True
    for bad in ({"parts": {}}, {"bed_level": "yes"}, {"parts": [{"a": 1}]},
                {"parts": [{"id": "1#0", "transform": [0] * 15}]}):
        with pytest.raises(ValueError):
            SliceRequest.from_json(bad)


def test_slice_request_orient():
    assert SliceRequest.from_json({}).orient is False
    assert SliceRequest.from_json({"orient": True}).orient is True
    with pytest.raises(ValueError):
        SliceRequest.from_json({"orient": "yes"})


def test_prime_tower_toggle():
    assert to_orca(normalize({"enable_prime_tower": False}), DEFAULT_PROCESS) == {"enable_prime_tower": "0"}
    assert to_orca(normalize({"enable_prime_tower": True}), DEFAULT_PROCESS) == {"enable_prime_tower": "1"}
    assert preset_values(DEFAULT_PROCESS)["enable_prime_tower"] is True  # on unless switched off


def test_support_critical_only_switches_to_trees():
    out = to_orca(normalize({"supports": True, "support_style": "grid", "support_coverage": "critical"}), DEFAULT_PROCESS)
    assert out["support_critical_regions_only"] == "1"
    assert (out["support_type"], out["support_style"]) == ("tree(auto)", "organic")  # Orca ignores it on grid
    assert to_orca(normalize({"support_coverage": "auto"}), DEFAULT_PROCESS)["support_critical_regions_only"] == "0"
    assert "support_critical_regions_only" not in to_orca(
        normalize({"supports": False, "support_coverage": "critical"}), DEFAULT_PROCESS)


def test_support_only_where_painted():
    def types(**o):
        got = to_orca(normalize({"support_coverage": "painted", **o}), DEFAULT_PROCESS)
        return got.get("support_type"), got.get("support_style")
    assert types(supports=True, support_style="trees") == ("tree(manual)", "organic")
    assert types(supports=True, support_style="snug") == ("normal(manual)", "snug")
    preset = preset_values(DEFAULT_PROCESS)["support_style"]     # no style chosen: the preset's own
    assert types(supports=True) == types(supports=True, support_style=preset)
    assert types(supports=False) == (None, None)
    assert to_orca(normalize({"support_coverage": "painted"}), DEFAULT_PROCESS)["support_critical_regions_only"] == "0"
    assert to_orca(normalize({"support_coverage": "auto"}), DEFAULT_PROCESS).get("support_type") is None


def test_support_fine_tuning_keys():
    got = to_orca(normalize({"support_interface_top_layers": 3, "support_interface_spacing": 0.2,
                             "support_object_xy_distance": 0.45, "bridge_no_support": True}), DEFAULT_PROCESS)
    assert got == {"support_interface_top_layers": "3", "support_interface_spacing": "0.2",
                   "support_object_xy_distance": "0.45", "bridge_no_support": "1"}
    assert preset_values(DEFAULT_PROCESS)["support_coverage"] == "auto"


def test_print_order_one_object_at_a_time():
    assert to_orca(normalize({"print_sequence": "by object"}), P) == {"print_sequence": "by object"}
    assert preset_values(P)["print_sequence"] == "by layer"
    with pytest.raises(ValueError):
        normalize({"print_sequence": "sideways"})


def test_a_preset_without_a_brim_shows_auto_like_orcaslicer():
    # OrcaSlicer uses auto_brim when the process leaves brim_type out; the sheet said Off (Dec 19, Display preset)
    from printhub.library.settings_spec import _FALLBACK
    assert _FALLBACK["brim_type"] == "auto_brim"


SWITCHES = ("reduce_infill_retraction", "infill_combination", "reduce_crossing_wall")


@pytest.mark.parametrize("key", SWITCHES)
def test_travel_and_infill_switches(key):
    assert normalize({key: True}) == {key: True} and normalize({key: False}) == {key: False}
    for bad in (1, "1", "on"):
        with pytest.raises(ValueError, match="must be on or off"):
            normalize({key: bad})
    assert to_orca({key: True}, P) == {key: "1"} and to_orca({key: False}, P) == {key: "0"}


def test_balanced_preset_switch_values():
    v = preset_values(P)
    assert {k: v[k] for k in SWITCHES} == {
        "reduce_infill_retraction": True, "infill_combination": False, "reduce_crossing_wall": True}


def test_switches_are_off_when_a_preset_has_no_value(monkeypatch):
    monkeypatch.setattr(orca, "resolve_profile", lambda *a: {})
    assert [preset_values(P)[k] for k in SWITCHES] == [False, False, False]


def test_help_text_reaches_the_app():
    by_id = {s["id"]: s for s in spec_json()["settings"]}
    assert all(by_id[k]["help"] for k in SWITCHES)
    assert by_id["wall_loops"]["help"] == ""
