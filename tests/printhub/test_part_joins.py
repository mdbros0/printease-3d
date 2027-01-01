"""Settings of single parts when models are put together (Add model, Combine plates) or taken apart (Split into parts)."""
import json
import re
import shutil
import zipfile
from xml.etree import ElementTree as ET

import pytest

from printhub.library import combine, edits
from printhub.library import split as split_mod
from printhub.library.combine import Limits, build_combined
from printhub.library.part_settings import NOZZLE_MARK, PartPlan, plate_part_settings
from printhub.library.split import SplitError, split_plate
from printhub.library.strip import strip_3mf
from printhub.library.threemf import read_3mf
from parted import Thing, Vol, boxes_3mf

LID, BODY = {"layer_height": "0.12", "wall_loops": "5"}, {"layer_height": "0.2", "wall_loops": "3"}
LIMITS = Limits(rod=60, radius=30, lid=200, bed=(256, 256), exclude=[])


def cube(name, settings=None, x=0, size=10, at=(50, 50), **kw):
    return Thing(name, [Vol([(x, 0, 0, size)], **kw)], settings or {}, at)


def md(el):
    return {m.get("key"): m.get("value") for m in el.findall("metadata") if m.get("key") not in ("name", "extruder")}


def made(path) -> dict:
    """{object name: [its settings, (subtype, settings) of each part inside]}"""
    root = ET.fromstring(zipfile.ZipFile(path).read("Metadata/model_settings.config"))
    return {next(m.get("value") for m in o.findall("metadata") if m.get("key") == "name"):
            [md(o), *((p.get("subtype"), md(p)) for p in o.findall("part"))] for o in root.findall("object")}


def triangles(path) -> str:
    z = zipfile.ZipFile(path)
    return "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".model"))


def added_to_a_plate(tmp_path, things, plan=None, host_config=True, **kw):
    """(what `made` says, what was lost) of a plate with one cube and the model `things` added to it."""
    host = boxes_3mf(tmp_path / "host.3mf", [[cube("Host")]], config=host_config)
    guest = boxes_3mf(tmp_path / "guest.3mf", [things])
    mid = "0123456789ab"
    lost: list = []
    info = read_3mf(host)
    ex = edits.extract_plate(strip_3mf(host, tmp_path / "s.3mf"), tmp_path / "e.3mf", 1, (0, 0))
    edits.apply_edits(ex, tmp_path / "out.3mf", info, 1, [{"id": f"+{mid}#0", "include": True, "transform": None}, {"id": f"+{mid}#1", "include": True}],
                      {mid: edits.AddedModel(guest, read_3mf(guest), "Guest")}, plan=plan, lost=lost, **kw)
    return made(tmp_path / "out.3mf").get("Guest"), lost


# ---------------------------------------------------------------- Add model

def test_an_added_model_keeps_the_settings_its_parts_agree_on(tmp_path):
    got, lost = added_to_a_plate(tmp_path, [cube("A", LID), cube("B", LID, at=(80, 50))])
    assert got == [LID] and lost == []


def test_an_added_model_whose_parts_differ_says_what_it_loses(tmp_path):
    """It moves as one part, and a part has one layer height; walls can differ inside a part, so they stay."""
    got, lost = added_to_a_plate(tmp_path, [cube("A", LID), cube("B", BODY, at=(80, 50)), cube("C", at=(110, 50))])
    assert got[0] == {} and [p[1] for p in got[1:]] == [{"wall_loops": "5"}, {"wall_loops": "3"}, {}]
    assert lost == [{"where": "Guest", "names": ["Layer height"]}]


def test_an_added_model_keeps_its_modifiers_and_seams(tmp_path):
    thing = Thing("A", [Vol([(0, 0, 0, 10)], attrs=' paint_seam="8"'), Vol([(2, 2, 2, 5)], {"sparse_infill_density": "80%"}, "modifier_part"),
                        Vol([(2, 2, 2, 5)], {"outer_wall_speed": "80"}, "modifier_part")], LID)
    got, lost = added_to_a_plate(tmp_path, [thing])
    assert got == [LID, ("normal_part", {}), ("modifier_part", {"sparse_infill_density": "80%"})] and lost == []
    assert triangles(tmp_path / "out.3mf").count('paint_seam="8"') == 12
    got, _ = added_to_a_plate(tmp_path, [thing], keep_support_marks=False)
    assert triangles(tmp_path / "out.3mf").count('paint_seam="8"') == 12


def test_the_users_settings_for_an_added_model(tmp_path):
    things = [cube("A", LID), cube("B", BODY, at=(80, 50))]
    plan = PartPlan(edits={"+0123456789ab": {"wall_loops": 8, "layer_height": 0.16}})
    got, lost = added_to_a_plate(tmp_path, things, plan)
    assert got[0] == {"wall_loops": "8", "layer_height": "0.16"} and not any(p[1] for p in got[1:]) and lost == []
    assert added_to_a_plate(tmp_path, things, PartPlan(use=False, edits=plan.edits)) == ([{}], [])


def test_part_supports_of_an_added_model_follow_the_plate(tmp_path):
    own = {"enable_support": "1", "support_type": "tree(auto)"}
    assert "enable_support" in added_to_a_plate(tmp_path, [cube("A", own)])[0][0]
    assert added_to_a_plate(tmp_path, [cube("A", own)], PartPlan(supports=False))[0] == [{}]


def test_an_added_model_keeps_its_settings_on_a_plain_file(tmp_path):
    assert added_to_a_plate(tmp_path, [cube("A", LID)], host_config=False)[0] == [LID]


# ---------------------------------------------------------------- Combine plates

def copy_arrange(model, vendor, machine, process, outdir, timeout=180, process_extra=None):
    outdir.mkdir(parents=True, exist_ok=True)
    return shutil.copy(model, outdir / "arranged.3mf")


def combined(tmp_path, monkeypatch, files, **kw):
    """(made, lost, the file) of files = [(name, plates)] with every plate ticked."""
    monkeypatch.setattr(combine.orca, "arrange_3mf", copy_arrange)
    items = []
    for name, plates, *nozzle in files:
        src = boxes_3mf(tmp_path / f"{name}.3mf", plates, *nozzle)
        items += [({"id": name, "name": name}, src, read_3mf(src), n + 1) for n in range(len(plates))]
    lost: list = []
    out = build_combined(items, "P", tmp_path / "work", lost=lost, **kw)
    return made(out), lost, out


def test_combined_plates_keep_their_part_settings(tmp_path, monkeypatch):
    got, lost, out = combined(tmp_path, monkeypatch, [("one", [[cube("A", LID)], [cube("B", BODY)]]),
                                                      ("two", [[cube("C", LID), cube("D", BODY, at=(80, 50))]]), ("three", [[cube("E", BODY)]])])
    assert {n: v[0] for n, v in got.items()} == {"A": LID, "B": BODY, "two · C": LID, "two · D": BODY, "three": BODY} and lost == []
    # and they are read again from the new model
    assert sorted(v["values"]["layer_height"] for v in plate_part_settings(out, 1).values()) == [0.12, 0.12, 0.2, 0.2, 0.2]


def test_combined_plates_follow_each_plates_own_setup(tmp_path, monkeypatch):
    plans = {("one", 1): PartPlan(use=False), ("one", 2): PartPlan(edits={"20": {"wall_loops": 9}}), ("two", 1): PartPlan(edits={"10": {"layer_height": None}})}
    got, lost, _ = combined(tmp_path, monkeypatch, [("one", [[cube("A", LID)], [cube("B", BODY)]]), ("two", [[cube("C", LID)]])], plans=plans)
    assert {n: v[0] for n, v in got.items()} == {"A": {}, "B": {**BODY, "wall_loops": "9"}, "two": {"wall_loops": "5"}} and lost == []


def test_the_combined_file_does_not_judge_layer_heights_by_the_first_designers_nozzle(tmp_path, monkeypatch):
    got, _, out = combined(tmp_path, monkeypatch, [("big", [[cube("A", LID)]], "0.6"), ("two", [[cube("C", LID)]])])
    assert got["A"][0] == {"wall_loops": "5"} and got["two"][0] == LID     # 0.12 was meant for a 0.6 mm nozzle in the first
    ps = json.loads(zipfile.ZipFile(out).read("Metadata/project_settings.config"))
    assert ps["nozzle_diameter"] == ["0.6"] and ps[NOZZLE_MARK] == "0.4"
    assert {"layer_height": 0.12, "wall_loops": 5} in [v["values"] for v in plate_part_settings(out, 1).values()]


def test_one_at_a_time_says_what_a_plate_loses(tmp_path, monkeypatch):
    got, lost, _ = combined(tmp_path, monkeypatch, [("one", [[cube("A", LID), cube("B", BODY, at=(80, 50))]]), ("two", [[cube("C", LID)]])],
                            mode="object", limits=LIMITS)
    values = {n.split()[0]: v for n, v in got.items()}
    assert values["one"][0] == {} and [p[1] for p in values["one"][1:]] == [{"wall_loops": "5"}, {"wall_loops": "3"}] and values["two"] == [LID]
    assert [x["names"] for x in lost] == [["Layer height"]] and lost[0]["where"].startswith("one")


# ---------------------------------------------------------------- Split into parts

def split(tmp_path, monkeypatch, things, plan=None):
    def no_arrange(*a, **k):
        raise AssertionError("nothing to arrange")
    monkeypatch.setattr(split_mod.orca, "arrange_3mf", no_arrange)
    src = boxes_3mf(tmp_path / "s.3mf", [things])
    lost: list = []
    r = split_plate(src, read_3mf(src), 1, "Model", "P", tmp_path / "work", plan=plan, lost=lost)
    return made(r.path), lost, r.path


def test_every_piece_gets_the_settings_of_its_part(tmp_path, monkeypatch):
    things = [Thing("A", [Vol([(0, 0, 0, 10), (20, 0, 0, 8)])], LID, (30, 50)), cube("B", BODY, at=(90, 50))]
    got, lost, out = split(tmp_path, monkeypatch, things)
    assert got == {"A 1": [LID], "A 2": [LID], "B": [BODY]} and lost == []
    assert len(plate_part_settings(out, 1)) == 3


def test_a_piece_gets_the_settings_of_its_own_mesh(tmp_path, monkeypatch):
    things = [Thing("A", [Vol([(0, 0, 0, 10)], {"sparse_infill_density": "50%"}), Vol([(20, 0, 0, 8)], {"wall_loops": "2"})], LID)]
    got, _, _ = split(tmp_path, monkeypatch, things)
    assert got == {"Model 1": [{**LID, "sparse_infill_density": "50%"}], "Model 2": [{**LID, "wall_loops": "2"}]}


def test_split_follows_the_plates_setup(tmp_path, monkeypatch):
    things = [Thing("A", [Vol([(0, 0, 0, 10), (20, 0, 0, 8)])], LID)]
    assert split(tmp_path, monkeypatch, things, PartPlan(use=False))[0] == {"Model 1": [{}], "Model 2": [{}]}
    shutil.rmtree(tmp_path / "work")
    got = split(tmp_path, monkeypatch, things, PartPlan(edits={"10": {"wall_loops": 7}}))[0]
    assert got["Model 1"] == got["Model 2"] == [{**LID, "wall_loops": "7"}]


def test_split_keeps_a_painted_seam(tmp_path, monkeypatch):
    things = [Thing("A", [Vol([(0, 0, 0, 10)], attrs=' paint_seam="8" paint_supports="4"'), Vol([(20, 0, 0, 8)])])]
    _, _, out = split(tmp_path, monkeypatch, things)
    xml = triangles(out)
    assert len(re.findall(r'<triangle [^>]*paint_seam="8"', xml)) == len(re.findall(r'<triangle [^>]*paint_supports="4"', xml)) == 12


def test_joined_meshes_that_differ_say_what_the_piece_loses(tmp_path, monkeypatch):
    """Two meshes that share corners are one loose piece, and it can have one number of walls."""
    things = [Thing("A", [Vol([(0, 0, 0, 10)], {"wall_loops": "2"}), Vol([(10, 0, 0, 10), (30, 0, 0, 5)], {"wall_loops": "4"})])]
    got, lost, _ = split(tmp_path, monkeypatch, things)
    assert got == {"Model 1": [{}], "Model 2": [{"wall_loops": "4"}]} and lost == [{"where": "Model 1", "names": ["Walls"]}]


def test_a_part_with_a_modifier_is_still_not_split(tmp_path, monkeypatch):
    with pytest.raises(SplitError, match="modifiers"):
        split(tmp_path, monkeypatch, [Thing("A", [Vol([(0, 0, 0, 10), (20, 0, 0, 8)]), Vol([(1, 1, 1, 4)], {"wall_loops": "8"}, "modifier_part")])])
