"""Settings of single parts in the API: what a plate starts with, suggestions, what was dropped, arrange, split and combine."""
import gzip
import json
import shutil
import struct
import zipfile

import pytest

import printhub.api.library as api
import printhub.library.split as split_mod
from printhub.library import edits
from test_api_slices import env, wait_done  # noqa: F401  (the logged-in app fixture)
from test_part_joins import BODY, LID, cube, made
from parted import Thing, Vol, boxes_3mf

LID_, BODY_ = {"layer_height": 0.12, "wall_loops": 5}, {"layer_height": 0.2, "wall_loops": 3}


def add(app, c, tmp, name, plates, **kw):
    f = boxes_3mf(tmp / f"{name}.3mf", plates, **kw)
    r = c.post("/api/library/upload", files={"file": (f.name, f.read_bytes())})
    mid = r.json()["model"]["id"]
    for _ in range(200):
        if c.get(f"/api/library/models/{mid}").json()["status"] == "ready":
            return mid
        import time
        time.sleep(0.02)
    raise AssertionError("not ready")


def two_plates():
    return [[cube("Lid", LID), cube("Box", at=(80, 50))], [cube("Lid", BODY), Thing("Odd", [Vol([(0, 0, 0, 10)]), Vol([(2, 2, 2, 4)], {"wall_loops": "8"}, "modifier_part")], at=(90, 50))]]


def defaults(c, mid, plate=1):
    return c.get(f"/api/library/models/{mid}/defaults?plate={plate}").json()


def test_defaults_say_what_the_designer_set_per_part(env):  # noqa: F811
    app, c, tmp = env
    mid = add(app, c, tmp, "Box", two_plates())
    d = defaults(c, mid)
    assert d["parts_own"] == {"10": {"values": LID_, "areas": []}} and d["part_settings"] == {} and d["use_part_settings"] is True
    d = defaults(c, mid, 2)
    assert d["parts_own"]["30"]["values"] == BODY_ and d["parts_own"]["40"] == {"values": {}, "areas": [{"name": "Odd 2", "kind": "modifier", "values": {"wall_loops": 8}}]}


def test_the_plates_own_choice_is_kept(env):  # noqa: F811
    app, c, tmp = env
    mid = add(app, c, tmp, "Box", two_plates())
    setup = {"process": "0.20 Balanced – PrintEase", "use_part_settings": False, "part_settings": {"20": {"wall_loops": 6, "brim_type": None}}}
    assert c.put(f"/api/library/models/{mid}/plates/1/setup", json=setup).status_code == 200
    d = defaults(c, mid)
    assert d["use_part_settings"] is False and d["part_settings"] == setup["part_settings"]
    assert defaults(c, mid, 2)["part_settings"] == {}
    assert c.put(f"/api/library/models/{mid}/plates/1/setup", json={"part_settings": {"20": {"speed_pct": 50}}}).status_code == 400


def test_suggested_settings_for_single_parts(env):  # noqa: F811
    app, c, tmp = env
    mid = add(app, c, tmp, "Box", two_plates())
    url = f"/api/library/models/{mid}/suggested"
    r = c.put(url, json={"parts": {"lid": {"wall_loops": 6}, "20": {"brim_type": "outer_only", "layer_height": None}}})
    assert r.status_code == 200, r.text
    # a name stands for every part called that, on any plate; stored by id, so it can be sent back as it is
    assert r.json()["suggested"]["parts"] == {"10": {"wall_loops": 6}, "30": {"wall_loops": 6}, "20": {"brim_type": "outer_only", "layer_height": None}}
    assert c.put(url, json=r.json()["suggested"]).json()["suggested"]["parts"] == r.json()["suggested"]["parts"]
    d = defaults(c, mid)
    assert d["part_settings"] == d["suggested_part_settings"] == {"10": {"wall_loops": 6}, "20": {"brim_type": "outer_only", "layer_height": None}}
    assert defaults(c, mid, 2)["part_settings"] == {"30": {"wall_loops": 6}}
    # a saved setup of the plate goes first
    c.put(f"/api/library/models/{mid}/plates/1/setup", json={"process": "0.20 Balanced – PrintEase"})
    d = defaults(c, mid)
    assert d["part_settings"] == {} and set(d["suggested_part_settings"]) == {"10", "20"}
    bad = c.put(url, json={"parts": {"Hinge": {"wall_loops": 6}}})
    assert bad.status_code == 400 and "Hinge" in bad.json()["detail"] and "Lid, Box, Odd" in bad.json()["detail"]
    for wrong in ({"speed_pct": 50}, {"wall_loops": 500}):
        assert c.put(url, json={"parts": {"Lid": wrong}}).status_code == 400
    # a replacing suggestion without parts clears them
    assert "parts" not in c.put(url, json={"process": "0.20 Balanced – PrintEase"}).json()["suggested"]


def test_what_was_dropped_by_name(env):  # noqa: F811
    app, c, tmp = env
    mid = add(app, c, tmp, "Box", [[cube("Lid", {**LID, "outer_wall_speed": "80", "fuzzy_skin": "all"})]])
    assert c.get(f"/api/library/models/{mid}/dropped").json() == {"dropped": [{"where": "Lid", "names": ["Outer wall speed", "Fuzzy skin"]}]}
    assert c.get("/api/library/models/nope/dropped").status_code == 404


def test_a_slice_remembers_the_part_settings(env):  # noqa: F811
    app, c, tmp = env
    mid = add(app, c, tmp, "Box", two_plates())
    r = c.post(f"/api/library/models/{mid}/slices", json={"plate": 1, "slots": {"1": 0}, "part_settings": {"20": {"wall_loops": 6}}})
    s = wait_done(c, r.json()["id"])
    assert s["settings"]["use_part_settings"] is True and s["settings"]["part_settings"] == {"20": {"wall_loops": 6}}
    r = c.post(f"/api/library/models/{mid}/slices", json={"plate": 1, "slots": {"1": 0}, "part_settings": {"30": {"wall_loops": 6}}})
    assert r.status_code == 400 and "unknown part 30" in r.json()["detail"]   # it is on plate 2


def test_arrange_knows_the_part_settings(env, monkeypatch):  # noqa: F811
    app, c, tmp = env
    seen = {}
    monkeypatch.setattr(edits, "arrange_plate", lambda *a, plan=None, **k: seen.update(plan=plan) or [])
    mid = add(app, c, tmp, "Box", two_plates())
    c.post(f"/api/library/models/{mid}/plates/1/arrange", json={"parts": [{"id": "10#0"}], "part_settings": {"20": {"brim_width": 8}}})
    assert seen["plan"].use is True and seen["plan"].edits == {"20": {"brim_width": 8}}
    c.post(f"/api/library/models/{mid}/plates/1/arrange", json={"parts": [{"id": "10#0"}], "use_part_settings": False})
    assert seen["plan"].use is False
    assert c.post(f"/api/library/models/{mid}/plates/1/arrange", json={"parts": [], "part_settings": {"20": {"x": 1}}}).status_code == 400


def test_the_flat_file_says_what_an_added_model_brings_and_loses(env):  # noqa: F811
    app, c, tmp = env
    mid = add(app, c, tmp, "Two", [[cube("Lid", {**LID, "brim_type": "no_brim"}), cube("Box", {**BODY, "brim_type": "no_brim"}, at=(80, 50))]])
    raw = gzip.decompress(c.get(f"/api/library/models/{mid}/flat").content)
    head = json.loads(raw[4:4 + struct.unpack("<I", raw[:4])[0]])
    assert head["part_settings"] == {"values": {"brim_type": "no_brim"}, "areas": [{"name": "Lid 1", "kind": "mesh", "values": {"wall_loops": 5}}, {"name": "Box 1", "kind": "mesh", "values": {"wall_loops": 3}}]}
    assert head["settings_lost"] == ["Layer height"]
    plain = add(app, c, tmp, "Plain", [[cube("A")]])
    raw = gzip.decompress(c.get(f"/api/library/models/{plain}/flat").content)
    head = json.loads(raw[4:4 + struct.unpack("<I", raw[:4])[0]])
    assert "part_settings" not in head and "settings_lost" not in head


def test_split_uses_the_saved_setup(env):  # noqa: F811
    app, c, tmp = env
    mid = add(app, c, tmp, "Pair", [[Thing("A", [Vol([(0, 0, 0, 10), (20, 0, 0, 8)])], LID, (50, 50))]])
    c.put(f"/api/library/models/{mid}/plates/1/setup", json={"part_settings": {"10": {"wall_loops": 7}}})
    r = c.post(f"/api/library/models/{mid}/plates/1/split", json={"process": "0.20 Balanced – PrintEase"})
    assert r.status_code == 200, r.text
    got = made(app.state.library.source_path(r.json()["model"]))
    assert [v[0] for v in got.values()] == [{**LID, "wall_loops": "7"}] * 2


def test_split_says_what_a_piece_lost(env, monkeypatch):  # noqa: F811
    app, c, tmp = env
    real = split_mod.split_plate

    def losing(*a, lost=None, **k):
        lost.append({"where": "A 1", "names": ["Walls"]})
        return real(*a, lost=lost, **k)
    monkeypatch.setattr(split_mod, "split_plate", losing)
    mid = add(app, c, tmp, "Pair", [[Thing("A", [Vol([(0, 0, 0, 10), (20, 0, 0, 8)])], LID, (50, 50))]])
    r = c.post(f"/api/library/models/{mid}/plates/1/split", json={"process": "0.20 Balanced – PrintEase"})
    assert "Not kept: A 1 (Walls)" in r.json()["model"]["notes"]


def test_combine_uses_the_saved_setups_and_says_what_was_lost(env, monkeypatch):  # noqa: F811
    app, c, tmp = env
    seen = {}

    def fake(items, process, work, mode="layers", supports=False, plans=None, lost=None):
        seen["plans"] = plans
        lost += [{"where": "Two", "names": ["Layer height", "Brim"]}]
        work.mkdir(parents=True, exist_ok=True)
        shutil.copy(items[0][1], work / "result.3mf")
        with zipfile.ZipFile(work / "result.3mf", "a") as z:
            z.writestr("Metadata/combined.txt", "x")
        return work / "result.3mf"
    monkeypatch.setattr(api, "build_combined", fake)
    a, b = add(app, c, tmp, "One", two_plates()), add(app, c, tmp, "Two", [[cube("C", LID)]])
    c.put(f"/api/library/models/{a}/plates/2/setup", json={"process": "P", "use_part_settings": False})
    c.put(f"/api/library/models/{b}/suggested", json={"parts": {"C": {"wall_loops": 9}}})
    r = c.post("/api/library/combine", json={"items": [{"model_id": a, "plate": 1}, {"model_id": a, "plate": 2}, {"model_id": b, "plate": 1}], "process": "P"})
    assert r.status_code == 200, r.text
    plans = seen["plans"]
    assert plans[a, 1].use and not plans[a, 1].edits and not plans[a, 2].use and plans[b, 1].edits == {"10": {"wall_loops": 9}}
    assert r.json()["model"]["notes"].endswith("Not kept: Two (Layer height, Brim)")


@pytest.mark.parametrize("setup, want", [
    ({"use_part_settings": False, "part_settings": {"10": {"wall_loops": 2}}}, (False, {"10": {"wall_loops": 2}})),
    ({"part_settings": {"10": {"wall_loops": 2}, "+0123456789ab": {"wall_loops": 2}}}, (True, {"10": {"wall_loops": 2}}))])
def test_the_source_plates_are_sliced_with_their_part_settings(env, monkeypatch, setup, want):  # noqa: F811
    app, c, tmp = env
    seen = []
    mid = add(app, c, tmp, "One", two_plates())
    c.put(f"/api/library/models/{mid}/plates/1/setup", json={"process": "0.20 Balanced – PrintEase", **setup})
    app.state.db.execute("insert into combined (model_id, sources_json) values (?, ?)", (mid, json.dumps([{"model_id": mid, "plate": 1, "name": "One"}])))
    monkeypatch.setattr(app.state.slicer, "submit", lambda m, req: seen.append((req.use_part_settings, req.part_settings)))
    assert c.post(f"/api/library/models/{mid}/combined/slice-sources").json() == {"queued": 1}
    assert seen == [want]
