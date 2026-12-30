import json

import pytest

from orcaslicer_mcp import orca
from printhub import defaults
from printhub.cc2.state import Slot
from printhub.library.settings_spec import preset_values, to_orca
from printhub.library.slicing import SliceRequest, filament_for, plan_tools
from printhub.library.threemf import Filament, ModelInfo, Plate

DASH = "–"
SLOTS = [Slot(0, 0, "PLA", "PLA", "#000000", 1), Slot(0, 1, "PLA", "PLA", "#FF0000", 1),
         Slot(0, 2, "PETG", "PETG", "#F72221", 1), Slot(0, 3, "PLA", "PLA", "#FFFFFF", 0)]


def _write(root, kind, sub, data):
    d = root / "Elegoo" / kind / sub
    d.mkdir(parents=True, exist_ok=True)
    (d / (data["name"] + ".json")).write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture(autouse=True)
def tree(tmp_path, monkeypatch):
    for name, col in (("Black", "#000000"), ("Grey", "#808080"), ("White", "#FFFFFF")):
        _write(tmp_path, "filament", "Mine", {"name": f"Unveil Matte PLA {DASH} {name}",
               "instantiation": "true", "filament_colour": [col]})
    for m in ("PLA", "PETG"):
        _write(tmp_path, "filament", "ECC2", {"name": f"Elegoo {m} @ECC2", "instantiation": "true"})
    _write(tmp_path, "process", "", {"name": "P", "instantiation": "true", "layer_height": "0.2",
           "sparse_infill_density": "15%", "wall_loops": "3", "enable_support": "0",
           "support_type": "normal(auto)", "brim_type": "no_brim"})
    _write(tmp_path, "process", "", {"name": "T", "instantiation": "true", "layer_height": "0.16",
           "sparse_infill_density": "20%", "wall_loops": "2", "enable_support": "1",
           "support_type": "tree(auto)", "brim_type": "auto_brim"})
    monkeypatch.setattr(orca, "find_exe", lambda: tmp_path / "orca.exe")
    monkeypatch.setattr(orca, "profiles_root", lambda exe: tmp_path)
    monkeypatch.setattr(defaults._now, "pla_prefix", "Unveil")


def info(n, colours=None):
    cols = colours or ["#FF0000", "#00FF00", "#0000FF", "#FFFF00", "#FF00FF"]
    return ModelInfo("bambu", "x", [Filament(i + 1, cols[i], "PLA") for i in range(n)], [], True)


def test_to_orca_values():
    assert to_orca({"layer_height": 0.20, "sparse_infill_density": 15, "wall_loops": 3, "supports": True,
                    "support_style": "trees", "brim_type": "no_brim"}, "P") == {
        "layer_height": "0.2", "sparse_infill_density": "15%", "wall_loops": "3",
        "enable_support": "1", "support_type": "tree(auto)", "support_style": "organic", "brim_type": "no_brim"}
    assert to_orca({"supports": False}, "P") == {"enable_support": "0"}
    assert to_orca({"supports": True, "support_style": "grid", "brim_type": "auto_brim"}, "P") == {
        "enable_support": "1", "support_type": "normal(auto)", "support_style": "grid", "brim_type": "auto_brim"}
    assert to_orca({}, "P") == {}


@pytest.mark.parametrize("bad", [{"layer_height": 0.5}, {"layer_height": 0.05}, {"infill_pct": 101},
                                 {"walls": 0}, {"walls": 11}, {"supports": "maybe"}, {"bogus": 1}])
def test_request_validation(bad):
    with pytest.raises(ValueError):
        SliceRequest.from_json({"plate": 1, "process": "P", "overrides": bad, "slots": {}})


@pytest.mark.parametrize("d", [{"plate": 0, "process": "P"}, {"plate": 1, "process": ""},
                               {"plate": 1, "process": "P", "slots": {"1": 4}},
                               {"plate": 1, "process": "P", "slots": {"x": 1}},
                               {"plate": True, "process": "P"}, []])
def test_request_shapes(d):
    with pytest.raises(ValueError):
        SliceRequest.from_json(d)


def test_request_accepts_string_keys():
    r = SliceRequest.from_json({"plate": 2, "process": "P", "slots": {"1": 0, 2: 3},
                                "overrides": {"layer_height": 0.2, "brim": False}})
    assert r.slots == {1: 0, 2: 3} and r.overrides["brim_type"] == "no_brim" and r.plate == 2


def test_preset_values():
    p, t = preset_values("P"), preset_values("T")
    assert (p["layer_height"], p["sparse_infill_density"], p["wall_loops"], p["supports"], p["brim_type"]) == (
        0.2, 15, 3, False, "no_brim")
    assert (t["layer_height"], t["sparse_infill_density"], t["wall_loops"], t["supports"], t["support_style"],
            t["brim_type"]) == (0.16, 20, 2, True, "trees", "auto_brim")


def test_plan_merges_colours_sharing_a_slot():
    plate = Plate(1, "", ["A"], [1, 2, 3, 5], [], None)
    plan = plan_tools(info(5), plate, {1: 0, 2: 1, 3: 1, 4: 2, 5: 0}, SLOTS)
    assert plan.extruder_map == {1: 1, 2: 2, 3: 2, 4: 1, 5: 1}
    assert plan.tool_trays == [0, 1] and plan.expected_tools == {1, 2}
    assert plan.merged == {0: [1, 5], 1: [2, 3]}
    assert plan.colours == ["#000000", "#FF0000"]


def test_plan_picks_unveil_for_matching_black_pla():
    name, colour = filament_for(Slot(0, 1, "PLA", "PLA", "#000000", 1), "#111111")
    assert name == f"Unveil Matte PLA {DASH} Black" and colour == "#000000"


def test_plan_generic_preset_by_material():
    assert filament_for(Slot(0, 2, "PETG", "PETG", "#F72221", 1), None)[0] == "Elegoo PETG @ECC2"
    # PLA always takes the nearest Unveil Matte profile (`pla_profile_prefix` is set above), even for a colour far from any of them
    assert filament_for(Slot(0, 2, "PLA", "PLA", "#F72221", 1), None)[0].startswith("Unveil Matte PLA")
    assert filament_for(Slot(0, 2, "ABS", "ABS", "#F72221", 1), None)[0] == "Elegoo PLA @ECC2"


def test_filament_for_unknown_slot():
    assert filament_for(None, "#12ab34") == ("Elegoo PLA @ECC2", "#12AB34")
    assert filament_for(None, None) == ("Elegoo PLA @ECC2", "#808080")


def test_plan_without_canvas_uses_file_colours():
    plate = Plate(1, "", [], [1, 2], [], None)
    plan = plan_tools(info(2), plate, {1: 0, 2: 3}, canvas=[])
    assert plan.filaments == ["Elegoo PLA @ECC2"] * 2 and plan.colours == ["#FF0000", "#00FF00"]


def test_plan_requires_a_slot_per_plate_colour():
    plate = Plate(1, "", [], [1, 2], [], None)
    with pytest.raises(ValueError, match="colour 2"):
        plan_tools(info(2), plate, {1: 0}, SLOTS)


def test_support_slot_maps_to_the_tool_of_its_tray():
    # colours 1,2 on trays 0 and 3 -> tools 1,2; "Slot 4" (tray 3) is tool 2, not tool 4
    p = plan_tools(info(2), Plate(1, "", [], [1, 2], [], None), {1: 0, 2: 3}, SLOTS, support_tray=3)
    assert p.tool_trays == [0, 3] and p.support_tool == 2 and p.support_only is None
    assert to_orca({"supports": True, "support_material": "4"}, "P", p.support_tool)["support_filament"] == "2"


def test_support_slot_not_on_the_plate_becomes_an_extra_tool():
    p = plan_tools(info(1), Plate(1, "", [], [1], [], None), {1: 0}, SLOTS, support_tray=2)
    assert p.tool_trays == [0, 2] and p.support_tool == p.support_only == 2
    assert len(p.filaments) == len(p.colours) == 2 and p.expected_tools == {1}


def test_support_tray_from_overrides():
    from printhub.library.settings_spec import support_tray
    assert support_tray({"supports": True, "support_material": "3"}) == 2
    assert support_tray({"supports": True, "support_material": "model"}) is None
    assert support_tray({"supports": False, "support_material": "3"}) is None


def test_hand_picked_profile_wins_over_the_automatic_one():
    plate = Plate(1, "", [], [1], [], None)
    auto = plan_tools(info(1), plate, {1: 0}, SLOTS)
    assert plan_tools(info(1), plate, {1: 0}, SLOTS, profiles={0: "Elegoo PLA Matte @ECC2"}).filaments == ["Elegoo PLA Matte @ECC2"]
    assert plan_tools(info(1), plate, {1: 0}, SLOTS, profiles={2: "x"}).filaments == auto.filaments


def test_request_parses_profiles():
    from printhub.library.slicing import SliceRequest
    r = SliceRequest.from_json({"plate": 1, "slots": {"1": 0}, "profiles": {"0": "Elegoo PLA @ECC2"}})
    assert r.profiles == {0: "Elegoo PLA @ECC2"}
    with pytest.raises(ValueError):
        SliceRequest.from_json({"plate": 1, "slots": {"1": 0}, "profiles": {"7": "x"}})


def test_preferred_colours_are_read_once_until_a_profile_file_changes(tmp_path, monkeypatch):
    from orcaslicer_mcp import orca
    from printhub.library import slicing

    d = tmp_path / slicing.VENDOR / "filament"
    d.mkdir(parents=True, exist_ok=True)
    f = d / "a.json"
    f.write_text("{}")
    calls = []
    monkeypatch.setattr(slicing, "_PREFERRED", {})
    monkeypatch.setattr(orca, "list_profiles", lambda *a, **k: ["Unveil A"])
    monkeypatch.setattr(orca, "resolve_profile", lambda *a, **k: calls.append(1) or {"filament_colour": ["#112233"]})
    assert slicing._preferred_colours(tmp_path) == {"Unveil A": "#112233"}
    slicing._preferred_colours(tmp_path)
    assert len(calls) == 1
    (d / "b.json").write_text("{}")  # a new profile file: read again
    slicing._preferred_colours(tmp_path)
    assert len(calls) == 2
