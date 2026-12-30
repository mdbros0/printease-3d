import json

from orcaslicer_mcp import orca
from printhub.cc2.state import Slot
from printhub.library import slicing
from printhub import defaults
from printhub.library.slicing import filament_for

UNVEIL_PREFIX = "Unveil Matte PLA – "


def _setup(monkeypatch, tmp_path, stored: dict[str, list]):
    monkeypatch.setattr(orca, "find_exe", lambda: tmp_path / "orca.exe")
    monkeypatch.setattr(orca, "profiles_root", lambda exe: tmp_path)
    monkeypatch.setattr(orca, "list_profiles", lambda *a, **k: list(stored))
    monkeypatch.setattr(orca, "resolve_profile",
                        lambda root, v, kind, name: {"filament_colour": stored[name]} if stored[name] else {})
    monkeypatch.setattr(slicing, "_PREFERRED", {})
    monkeypatch.setattr(defaults._now, "pla_prefix", UNVEIL_PREFIX)
    (tmp_path / slicing.VENDOR / "filament").mkdir(parents=True, exist_ok=True)


def pick(colour):
    return filament_for(Slot(0, 0, "PLA", "PLA", colour, 1), None)[0]


def names(*words):
    return {UNVEIL_PREFIX + w: [] for w in words}


def test_name_colour_decides_when_no_stored_colour(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, names("Black", "Grey", "White"))
    assert pick("#FFFFFF") == UNVEIL_PREFIX + "White"
    assert pick("#808080") == UNVEIL_PREFIX + "Grey"
    assert pick("#000000") == UNVEIL_PREFIX + "Black"
    assert pick("#FF0000") in {UNVEIL_PREFIX + w for w in ("Black", "Grey", "White")}


def test_gray_spelling_and_other_colours(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, names("Black", "Gray", "Red"))
    assert pick("#909090") == UNVEIL_PREFIX + "Gray"
    assert pick("#EE1111") == UNVEIL_PREFIX + "Red"


def test_stored_colour_wins_over_name(monkeypatch, tmp_path):
    stored = {UNVEIL_PREFIX + "Black": ["#FFFFFF"], UNVEIL_PREFIX + "White": []}
    _setup(monkeypatch, tmp_path, stored)
    # Black profile says it is white; White is by name white too -> tie -> name order: Black first
    assert pick("#FFFFFF") == UNVEIL_PREFIX + "Black"
    stored2 = {UNVEIL_PREFIX + "Black": ["#FF0000"], UNVEIL_PREFIX + "Grey": []}
    _setup(monkeypatch, tmp_path, stored2)
    assert pick("#FF0000") == UNVEIL_PREFIX + "Black"


def test_unknown_name_loses_to_known(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, names("Zebra", "White"))
    assert pick("#000000") == UNVEIL_PREFIX + "White"
    _setup(monkeypatch, tmp_path, names("Zebra", "Mystery"))
    assert pick("#000000") == UNVEIL_PREFIX + "Mystery"  # all unknown: name order


def test_ties_break_by_name_order(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, {UNVEIL_PREFIX + "Silver": ["#AAAAAA"], UNVEIL_PREFIX + "Gold": ["#AAAAAA"]})
    assert pick("#AAAAAA") == UNVEIL_PREFIX + "Gold"


def test_without_own_profiles_pla_gets_the_stock_one(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, names("Black"))
    monkeypatch.setattr(defaults._now, "pla_prefix", "")
    assert pick("#000000") == "Elegoo PLA @ECC2"


def test_own_profiles_in_the_data_folder_are_picked_and_noticed(monkeypatch, tmp_path):
    root, own = tmp_path / "root", tmp_path / "own"
    (root / slicing.VENDOR / "filament").mkdir(parents=True)
    (own / "filament").mkdir(parents=True)

    def add(word):
        n = UNVEIL_PREFIX + word
        (own / "filament" / f"{n}.json").write_text(json.dumps({"name": n, "instantiation": "true"}), encoding="utf-8")

    monkeypatch.setenv("ORCA_USER_PROFILES", str(own))
    monkeypatch.setattr(orca, "find_exe", lambda: tmp_path / "orca.exe")
    monkeypatch.setattr(orca, "profiles_root", lambda exe: root)
    monkeypatch.setattr(slicing, "_PREFERRED", {})
    monkeypatch.setattr(defaults._now, "pla_prefix", UNVEIL_PREFIX)
    add("Black")
    assert pick("#FFFFFF") == UNVEIL_PREFIX + "Black"
    add("White")
    assert pick("#FFFFFF") == UNVEIL_PREFIX + "White"
