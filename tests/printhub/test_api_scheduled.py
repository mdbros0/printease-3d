from datetime import datetime, timedelta, timezone

from test_api_slices import env  # noqa: F401  (env is a fixture)

PAYLOAD = {"filename": "a.gcode", "slot_map": [{"t": 0, "canvas_id": 0, "tray_id": 1}], "timelapse": False, "bed_level": True}


def test_schedule_and_cancel(env):
    app, c, tmp = env
    at = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    assert c.post("/api/scheduled", json={"payload": PAYLOAD, "start_at": at}).status_code == 400
    assert c.post("/api/scheduled", json={"payload": PAYLOAD, "start_at": at, "bed_clear": False}).status_code == 400
    job = c.post("/api/scheduled", json={"payload": PAYLOAD, "start_at": at, "bed_clear": True})
    assert job.status_code == 200, job.text
    assert c.post("/api/scheduled", json={"payload": PAYLOAD, "start_at": at, "bed_clear": True}).status_code == 409
    assert c.get("/api/scheduled").json()["waiting"]["id"] == job.json()["id"]
    assert c.delete(f"/api/scheduled/{job.json()['id']}").json()["state"] == "cancelled"
    assert c.delete(f"/api/scheduled/{job.json()['id']}").status_code == 409
    assert c.get("/api/scheduled").json()["waiting"] is None
    far = (datetime.now(timezone.utc) + timedelta(hours=30)).isoformat()
    assert c.post("/api/scheduled", json={"payload": PAYLOAD, "start_at": far, "bed_clear": True}).status_code == 422
    assert "scheduled_start" in c.get("/api/push/prefs").json()


def test_mcp_cannot_schedule(env):
    app, c, tmp = env
    at = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    r = c.post("/api/scheduled", json={"payload": PAYLOAD, "start_at": at, "bed_clear": True},
               headers={"authorization": f"Bearer {app.state.mcp_key}"}, cookies={})
    assert r.status_code == 403
