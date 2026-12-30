
import pytest

from printhub.library.presets import DuplicateName, PlateSetups, Presets

from test_api_library import env, upload  # noqa: F401  (fixtures)

VALUES = {"layer_height": 0.2, "sparse_infill_density": 15, "wall_loops": 3, "supports": False}


@pytest.fixture
def pv(monkeypatch):
    import printhub.api.slices as api
    monkeypatch.setattr(api, "preset_values", lambda p: dict(VALUES))


def test_preset_crud_and_duplicate_name(env):
    app, c, tmp = env
    r = c.post("/api/settings/presets", json={"name": "Strong", "process": "P", "overrides": {"walls": 5}})
    assert r.status_code == 201 and r.json()["overrides"] == {"wall_loops": 5}
    pid = r.json()["id"]
    assert c.post("/api/settings/presets", json={"name": "Strong", "process": "P"}).status_code == 409
    assert c.post("/api/settings/presets", json={"name": "Bad", "process": "P", "overrides": {"nope": 1}}).status_code == 400
    assert c.patch(f"/api/settings/presets/{pid}", json={"name": "Stronger"}).json()["name"] == "Stronger"
    assert [x["name"] for x in c.get("/api/settings/presets").json()] == ["Stronger"]
    assert c.delete(f"/api/settings/presets/{pid}").status_code == 200
    assert c.delete(f"/api/settings/presets/{pid}").status_code == 404
    with pytest.raises(DuplicateName):
        p = Presets(app.state.db)
        p.create("A", "P", {})
        p.create("A", "P", {})


def test_setup_round_trip_and_delete_with_model(env):
    app, c, tmp = env
    mid = upload(c, tmp).json()["model"]["id"]
    url = f"/api/library/models/{mid}/plates/1/setup"
    assert c.get(url).status_code == 404
    setup = {"process": "P", "overrides": {"infill_pct": 30}, "slots": {"1": 2}, "colour_mode": "single",
             "single_slot": 2, "parts": None, "bed_level": True}
    r = c.put(url, json=setup)
    assert r.status_code == 200 and r.json()["setup"]["overrides"] == {"sparse_infill_density": 30}
    assert c.get(url).json()["setup"]["slots"] == {"1": 2}
    assert c.put(url, json={"bogus": 1}).status_code == 400
    assert c.put(url, json={"slots": {"1": "x"}}).status_code == 400
    assert c.put(f"/api/library/models/nope/plates/1/setup", json={}).status_code == 404
    app.state.library.delete(mid)
    assert PlateSetups(app.state.db).get(mid, 1) is None


def test_defaults_prefer_setup_then_suggested(env, pv):
    app, c, tmp = env
    mid = upload(c, tmp).json()["model"]["id"]
    d = c.get(f"/api/library/models/{mid}/defaults?plate=1").json()
    assert d["process"] == "0.20 Balanced – PrintEase" and d["setup"] is None and d["preset_values"] == VALUES
    app.state.library.set_suggested(mid, {"process": "S", "overrides": {"infill_pct": 40}})
    d = c.get(f"/api/library/models/{mid}/defaults?plate=1").json()
    assert d["process"] == "S" and d["overrides"]["sparse_infill_density"] == 40
    c.put(f"/api/library/models/{mid}/plates/1/setup", json={"process": "T", "overrides": {"walls": 6}})
    d = c.get(f"/api/library/models/{mid}/defaults?plate=1").json()
    assert d["process"] == "T" and d["overrides"]["wall_loops"] == 6
    assert d["overrides"]["sparse_infill_density"] == 15 and d["setup"]["process"] == "T"
    d2 = c.get(f"/api/library/models/{mid}/defaults?plate=2").json()
    assert d2["process"] == "S" and d2["setup"] is None


def test_bad_suggestion_is_ignored(env, pv):
    app, c, tmp = env
    mid = upload(c, tmp).json()["model"]["id"]
    app.state.library.set_suggested(mid, {"process": "S", "overrides": {"nope": 1}})
    r = c.get(f"/api/library/models/{mid}/defaults")
    assert r.status_code == 200 and r.json()["process"] == "0.20 Balanced – PrintEase"


def test_suggested_newer_flag(env, pv):
    app, c, tmp = env
    mid = upload(c, tmp).json()["model"]["id"]
    c.put(f"/api/library/models/{mid}/plates/1/setup", json={"process": "T"})
    app.state.db.execute("update plate_setups set updated='2020-01-01T00:00:00+00:00'")
    assert c.get(f"/api/library/models/{mid}/defaults").json()["suggested_newer"] is False
    app.state.library.set_suggested(mid, {"process": "S"})
    assert c.get(f"/api/library/models/{mid}/defaults").json()["suggested_newer"] is True
    c.put(f"/api/library/models/{mid}/plates/1/setup", json={"process": "T"})
    app.state.db.execute("update plate_setups set updated='2999-01-01T00:00:00+00:00'")
    assert c.get(f"/api/library/models/{mid}/defaults").json()["suggested_newer"] is False


def test_spec_route_requires_session(env):
    app, c, tmp = env
    ok = c.get("/api/settings/spec")
    assert ok.status_code == 200 and ok.json()["settings"]
    c.cookies.clear()
    for path in ("/api/settings/spec", "/api/settings/presets", "/api/settings/preset-values?process=x"):
        assert c.get(path).status_code == 401


def test_setup_keeps_orient_and_rejects_a_non_boolean():
    from printhub.library.presets import validate_setup
    assert validate_setup({"orient": True})["orient"] is True
    with pytest.raises(ValueError):
        validate_setup({"orient": "yes"})
