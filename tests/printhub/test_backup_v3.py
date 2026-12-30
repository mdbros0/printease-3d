"""Backup format 3: spool prices, cost settings, maintenance tasks and the calibration log round-trip."""
from test_backup_v2 import _spool
from test_filament_copies import STOCK, env  # noqa: F401  (fixture)


def test_round_trip_restores_prices_costs_maintenance_and_calibration(env):
    c, _ = env
    s = _spool(c, "White", tray=0, rem=700)
    c.patch(f"/api/spools/{s['id']}", json={"price": 21.5})
    c.put("/api/stats/settings", json={"currency": "€", "kwh_price": 0.3})
    own = c.post("/api/maintenance", json={"name": "Clean the PEI sheet", "interval_h": 40}).json()
    builtin = next(t for t in c.get("/api/maintenance").json()["tasks"] if t["builtin"])
    c.patch(f"/api/maintenance/{builtin['id']}", json={"interval_h": 77})
    c.post("/api/library/filaments/calibration", json={"filament": STOCK, "flow": 0.95, "note": "flow test"})
    data = c.get("/api/settings/export").json()
    assert data["format"] == 3 and data["spool_prices"] == {str(s["id"]): 21.5}
    assert data["cost_settings"]["currency"] == "€"
    assert {t["name"] for t in data["maintenance"]} >= {"Clean the PEI sheet", builtin["name"]}
    assert [(e["filament"], e["key"], e["value"]) for e in data["calibration_log"]] == [(STOCK + " – My copy", "flow", 0.95)]

    db = c.app.state.db
    for t in ("spool_prices", "calibration_log"):
        db.execute(f"delete from {t}", ())
    db.execute("delete from maintenance where builtin=0", ())
    db.execute("update maintenance set interval_h=10", ())
    db.execute("delete from settings where k='cost'", ())
    r = c.post("/api/settings/import", json=data)
    assert r.status_code == 200, r.text
    assert c.get("/api/spools").json()["spools"][0]["price"] == 21.5
    assert c.get("/api/stats/settings").json()["currency"] == "€"
    tasks = {t["name"]: t for t in c.get("/api/maintenance").json()["tasks"]}
    assert tasks["Clean the PEI sheet"]["interval_h"] == 40 and tasks[builtin["name"]]["interval_h"] == 77
    log = c.get("/api/library/filaments/calibration", params={"name": STOCK + " – My copy"}).json()
    assert [(e["key"], e["value"], e["note"]) for e in log] == [("flow", 0.95, "flow test")]
    # importing again adds nothing twice
    c.post("/api/settings/import", json=data)
    assert len([t for t in c.get("/api/maintenance").json()["tasks"] if t["name"] == "Clean the PEI sheet"]) == 1
    assert len(c.get("/api/library/filaments/calibration", params={"name": STOCK + " – My copy"}).json()) == 1
    assert own["id"]


def test_bad_maintenance_entries_are_skipped_one_by_one(env):
    c, _ = env
    data = c.get("/api/settings/export").json()
    data["maintenance"] = [{"name": "Good", "interval_h": 20, "since_h": 1}, {"name": "Bad", "interval_h": 20, "since_h": [1]},
                           {"name": "", "interval_h": 20}, "junk", {"name": "Also good", "interval_h": 30}]
    r = c.post("/api/settings/import", json=data)
    assert r.status_code == 200, r.text
    names = {t["name"] for t in c.get("/api/maintenance").json()["tasks"]}
    assert {"Good", "Also good"} <= names and "Bad" not in names
    assert any("maintenance" in p for p in r.json()["problems"])


def test_reimport_does_not_rearm_a_notified_overdue_task(env):
    c, _ = env
    t = c.post("/api/maintenance", json={"name": "Grease rods", "interval_h": 5}).json()
    db = c.app.state.db
    db.execute("update maintenance set done_at_h=done_at_h-10, notified=1 where id=?", (t["id"],))
    data = c.get("/api/settings/export").json()
    c.post("/api/settings/import", json=data)
    assert db.execute("select notified from maintenance where id=?", (t["id"],)).fetchone()[0] == 1
