from test_api_slices import env  # noqa: F401  (env is a fixture)


def test_maintenance_api_round_trip(env):
    app, c, tmp = env
    body = c.get("/api/maintenance").json()
    assert body["hours"] == 0 and len(body["tasks"]) == 6
    made = c.post("/api/maintenance", json={"name": "Dry filament", "interval_h": 24}).json()
    assert c.patch(f"/api/maintenance/{made['id']}", json={"interval_h": -1}).status_code == 422
    assert c.patch(f"/api/maintenance/{made['id']}", json={"interval_h": 12}).json()["interval_h"] == 12
    assert c.post(f"/api/maintenance/{made['id']}/done").json()["since_h"] == 0
    builtin = body["tasks"][0]["id"]
    assert c.delete(f"/api/maintenance/{builtin}").status_code == 409
    assert c.delete(f"/api/maintenance/{made['id']}").status_code == 200
    assert c.delete(f"/api/maintenance/{made['id']}").status_code == 404
    assert c.post("/api/maintenance", json={"name": "", "interval_h": 5}).status_code == 422
    assert "maintenance_due" in c.get("/api/push/prefs").json()
