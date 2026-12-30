from dataclasses import replace

from printhub.cc2.link import PrinterError
from printhub.push import PushService

from fakes import IDLE, PRINTING
from test_api_slices import env  # noqa: F401  (env is a fixture)


def test_spool_low_is_a_push_pref(env):
    app, c, tmp = env
    assert "spool_low" in app.state.push.prefs()
    assert PushService(app.state.db, tmp).prefs()["spool_low"] is True


def test_spool_crud_and_slots(env):
    app, c, tmp = env
    r = c.post("/api/spools", json={"name": "A", "material": "PLA", "colour": "#FFFFFF", "start_g": 1000})
    assert r.status_code == 200
    sid = r.json()["id"]
    assert c.post(f"/api/spools/{sid}/assign", json={"tray_id": 0}).json()["tray_id"] == 0
    assert c.patch(f"/api/spools/{sid}", json={"remaining_g": 400}).json()["remaining_g"] == 400
    assert c.patch(f"/api/spools/{sid}", json={"tray_id": 3}).status_code == 400
    assert c.patch("/api/spools/99", json={"name": "x"}).status_code == 404
    body = c.get("/api/spools").json()
    assert body["spools"][0]["name"] == "A" and len(body["slots"]) == 4
    assert body["slots"][0]["spool"]["id"] == sid and body["slots"][0]["mismatch"] is False
    assert c.post("/api/spools", json={"name": "", "material": "PLA", "colour": "#FFFFFF", "start_g": 1}).status_code == 400
    assert c.post("/api/spools", json={"name": "B", "material": "PLA", "colour": "red", "start_g": 1}).status_code == 400


def test_import_route_and_409(env):
    app, c, tmp = env
    rows = {"rows": [{"name": "A", "material": "PLA", "colour": "#FFFFFF", "start_g": 1000, "remaining_g": 600,
                      "tray_id": 2}]}
    assert c.post("/api/spools/import", json=rows).json() == {"imported": 1}
    assert c.post("/api/spools/import", json=rows).status_code == 409


def test_confirm_deduction_route(env):
    app, c, tmp = env
    sid = c.post("/api/spools", json={"name": "A", "material": "PLA", "colour": "#FFFFFF",
                                      "start_g": 1000}).json()["id"]
    c.post(f"/api/spools/{sid}/assign", json={"tray_id": 1})
    app.state.link.replies[1046] = {"color_map": [{"t": 0}, {"t": 1}], "total_filament_used": 9}
    p = replace(PRINTING, filename="ext.gcode")
    for s in (p, replace(p, progress=100), IDLE):
        app.state.link.state = s
        c.portal.call(app.state.history.feed, s)
    row = c.get("/api/history").json()[0]
    assert row["deduction"] == "needs_confirm"
    assert c.post(f"/api/history/{row['id']}/deduct", json={"grams": {"1": 7.5}}).status_code == 200
    assert c.get("/api/spools").json()["spools"][0]["remaining_g"] == 992.5
    assert c.get("/api/history").json()[0]["deduction"] == "done"
    assert c.post(f"/api/history/{row['id']}/deduct", json={"grams": {"1": 1}}).status_code == 409
    assert c.post("/api/history/999/deduct", json={"grams": {}}).status_code == 404


def test_deduct_rejects_non_finite_grams(env):
    app, c, tmp = env
    app.state.link.replies[1046] = {"color_map": [{"t": 0}, {"t": 1}], "total_filament_used": 9}
    p = replace(PRINTING, filename="ext2.gcode")
    for s in (p, replace(p, progress=100), IDLE):
        app.state.link.state = s
        c.portal.call(app.state.history.feed, s)
    pid = c.get("/api/history").json()[0]["id"]
    r = c.post(f"/api/history/{pid}/deduct", content='{"grams": {"1": NaN}}',
               headers={"content-type": "application/json"})
    assert r.status_code == 400
    r = c.post(f"/api/history/{pid}/deduct", content='{"grams": {"1": 1e999}}',
               headers={"content-type": "application/json"})
    assert r.status_code == 400


def test_import_route_409_when_spools_exist(env):
    app, c, tmp = env
    c.post("/api/spools", json={"name": "A", "material": "PLA", "colour": "#FFFFFF", "start_g": 1000})
    r = c.post("/api/spools/import", json={"rows": [{"name": "B", "material": "PLA", "colour": "#000000",
                                                     "start_g": 1000}]})
    assert r.status_code == 409
    assert len(c.get("/api/spools").json()["spools"]) == 1


def test_spool_history_lists_prints_and_credits_old_ones_by_slot(env):
    app, c, tmp = env
    sid = c.post("/api/spools", json={"name": "A", "material": "PLA", "colour": "#FFFFFF", "start_g": 1000}).json()["id"]
    c.post(f"/api/spools/{sid}/assign", json={"tray_id": 1})
    app.state.link.replies[1046] = {"color_map": [{"t": 0}, {"t": 1}], "total_filament_used": 9}
    p = replace(PRINTING, filename="ext.gcode")
    for s in (p, replace(p, progress=100), IDLE):
        app.state.link.state = s
        c.portal.call(app.state.history.feed, s)
    pid = c.get("/api/history").json()[0]["id"]
    assert c.get(f"/api/spools/{sid}/history").json() == []
    assert c.post(f"/api/history/{pid}/deduct", json={"grams": {"1": 7.5}}).status_code == 200
    rows = c.get(f"/api/spools/{sid}/history").json()
    assert [(r["id"], r["grams"]) for r in rows] == [(pid, 7.5)]
    # a print deducted before per-spool records existed only has by_tray: the spool now in that slot gets it
    import json
    g = json.loads(app.state.db.execute("select grams_json from prints where id=?", (pid,)).fetchone()[0])
    g.pop("by_spool")
    app.state.db.execute("update prints set grams_json=? where id=?", (json.dumps(g), pid))
    assert [r["grams"] for r in c.get(f"/api/spools/{sid}/history").json()] == [7.5]
    assert c.get("/api/spools/99/history").status_code == 404
