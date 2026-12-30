from orcaslicer_mcp import orca

from test_filament_copies import STOCK, env  # noqa: F401  (env is a fixture)

MINE = STOCK + " – My copy"


def test_pressure_advance_is_saved_with_its_switch_and_reset_removes_both(env):
    c, root = env
    r = c.post("/api/library/filament-copies", json={"base": STOCK, "values": {"pa": 0.037}})
    assert r.status_code == 201 and r.json()["values"]["pa"] == 0.037
    flat = orca.resolve_profile(root, "Elegoo", "filament", MINE)
    assert flat["pressure_advance"] == ["0.037"] and flat["enable_pressure_advance"] == ["1"]
    assert c.put("/api/library/filament-copies", json={"name": MINE, "values": {"pa": 0.3}}).status_code == 400
    c.post("/api/library/filament-copies/reset", json={"name": MINE})
    flat = orca.resolve_profile(root, "Elegoo", "filament", MINE)
    assert "pressure_advance" not in flat and "enable_pressure_advance" not in flat


def test_calibration_changes_are_logged_with_a_note(env):
    c, root = env
    c.post("/api/library/filament-copies", json={"base": STOCK, "values": {"flow": 0.98, "nozzle": 215}, "note": "flow test"})
    c.put("/api/library/filament-copies", json={"name": MINE, "values": {"flow": 0.96, "fan_max": 80}})
    log = c.get("/api/library/filaments/calibration", params={"name": MINE}).json()
    assert [(e["key"], e["value"]) for e in log] == [("flow", 0.96), ("nozzle", 215.0)]   # flow 0.98 was unchanged; fans aren't calibration
    assert log[1]["note"] == "flow test" and log[0]["on_date"]


def test_save_calibration_creates_the_copy_then_updates_it(env):
    c, root = env
    r = c.post("/api/library/filaments/calibration", json={"filament": STOCK, "flow": 0.95, "pressure_advance": 0.03, "note": "PA tower"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["profile"]["name"] == MINE and body["profile"]["values"]["flow"] == 0.95 and body["profile"]["values"]["pa"] == 0.03
    r = c.post("/api/library/filaments/calibration", json={"filament": STOCK, "max_flow": 18})
    assert r.json()["profile"]["name"] == MINE and r.json()["profile"]["values"]["max_flow"] == 18
    assert {e["key"] for e in r.json()["log"]} == {"flow", "pa", "max_flow"}
    assert c.post("/api/library/filaments/calibration", json={"filament": STOCK}).status_code == 400
    assert c.post("/api/library/filaments/calibration", json={"filament": STOCK, "flow": 3}).status_code == 400
    assert c.post("/api/library/filaments/calibration", json={"filament": "Nope PLA", "flow": 0.9}).status_code == 404


def test_reset_is_logged_and_deleting_the_copy_clears_its_log(env):
    c, root = env
    c.post("/api/library/filament-copies", json={"base": STOCK, "values": {"flow": 0.91}, "note": "flow test"})
    c.post("/api/library/filament-copies/reset", json={"name": MINE})
    log = c.get("/api/library/filaments/calibration", params={"name": MINE}).json()
    assert log[0]["key"] == "flow" and log[0]["value"] != 0.91 and log[0]["note"] == "Reset to stock"
    assert c.delete("/api/library/filament-copies", params={"name": MINE}).status_code == 200
    assert c.get("/api/library/filaments/calibration", params={"name": MINE}).json() == []
