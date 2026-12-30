"""Backup format 2: spools, spool history and local settings round-trip; credentials never leave."""
import json

from test_filament_copies import STOCK, env  # noqa: F401  (fixture)


def _spool(c, name, tray=None, rem=None):
    sp = c.post("/api/spools", json={"name": name, "material": "PLA", "colour": "#FFFFFF", "start_g": 1000,
                                     "remaining_g": rem}).json()
    return c.app.state.spools.assign(sp["id"], tray) if tray is not None else sp


def _print(db, fname, started, by_spool):
    db.execute("insert into prints (printer_filename, started, ended, result, progress, grams_json, deduction) "
               "values (?,?,?,?,?,?,?)", (fname, started, started, "completed", 100, json.dumps({"by_spool": by_spool}), "done"))


def test_export_is_format_2_with_spools_and_history(env):
    c, _ = env
    s = _spool(c, "White", tray=0, rem=700)
    _print(c.app.state.db, "a.gcode", "2026-12-01T10:00:00+00:00", {str(s["id"]): 12.5})
    d = c.get("/api/settings/export").json()
    assert d["format"] == 3
    assert [x["name"] for x in d["spools"]] == ["White"] and d["spools"][0]["remaining_g"] == 700
    assert d["spool_history"] == [{"filename": "a.gcode", "started": "2026-12-01T10:00:00+00:00", "ended": "2026-12-01T10:00:00+00:00",
                                   "result": "completed", "progress": 100, "by_spool": {str(s["id"]): 12.5}}]


def test_round_trip_restores_spools_and_history_after_wipe(env):
    c, _ = env
    s = _spool(c, "White", tray=1, rem=640)
    _spool(c, "Old", rem=100)
    c.patch(f"/api/spools/{s['id']}", json={"archived": False})
    _print(c.app.state.db, "a.gcode", "2026-12-01T10:00:00+00:00", {str(s["id"]): 12.5})
    data = c.get("/api/settings/export").json()
    db = c.app.state.db
    db.execute("delete from spools", ())
    db.execute("delete from prints", ())
    r = c.post("/api/settings/import", json=data).json()
    assert r["spools"] == 2 and r["history"] == 1
    got = {x["name"]: x for x in c.get("/api/spools?include_archived=true").json()["spools"]}
    assert got["White"]["id"] == s["id"] and got["White"]["tray_id"] == 1 and got["White"]["remaining_g"] == 640
    hist = c.get(f"/api/spools/{s['id']}/history").json()
    assert [h["grams"] for h in hist] == [12.5]
    # importing the same file again replaces, never duplicates
    c.post("/api/settings/import", json=data)
    assert len(c.get("/api/spools?include_archived=true").json()["spools"]) == 2
    assert len(c.get(f"/api/spools/{s['id']}/history").json()) == 1


def test_format_1_still_imports_and_leaves_spools_alone(env):
    c, _ = env
    _spool(c, "Keep", rem=500)
    r = c.post("/api/settings/import", json={"format": 1, "app": "printhub", "process_presets": [], "filament_copies": []})
    assert r.status_code == 200
    assert [x["name"] for x in c.get("/api/spools").json()["spools"]] == ["Keep"]


def test_bad_spool_data_rejected_and_nothing_replaced(env):
    c, _ = env
    _spool(c, "Keep", rem=500)
    bad = {"format": 2, "app": "printhub", "spools": [{"name": "X", "material": "PLA", "colour": "#FFFFFF", "start_g": "lots"}]}
    assert c.post("/api/settings/import", json=bad).status_code == 400
    assert [x["name"] for x in c.get("/api/spools").json()["spools"]] == ["Keep"]
    assert c.post("/api/settings/import", json={"format": 4, "app": "printhub"}).status_code == 400


def test_export_never_contains_credentials(env, tmp_path):
    c, _ = env
    secrets = {"thingiverse.json": "TVSECRET-111", "bambu.json": "BAMBUSECRET-222", "mqtt_client_id": "MQTTID-333",
               "vapid_private.pem": "VAPIDSECRET-444", "mcp.key": "MCPKEY-555"}
    for name, val in secrets.items():
        (tmp_path / name).write_text(json.dumps({"token": val}), encoding="utf-8")
    db = c.app.state.db
    db.execute("insert into push_subs (endpoint, keys_json, created) values (?,?,?)",
               ("https://push.example/ENDPOINT-666", '{"p256dh":"PUSHKEY-777"}', "2026-12-01"))
    _spool(c, "White", tray=0)
    text = c.get("/api/settings/export").text
    from test_filament_copies import TOKEN
    for needle in [*secrets.values(), "ENDPOINT-666", "PUSHKEY-777", TOKEN, "4826"]:
        assert needle not in text
    allowed = {"format", "app", "exported", "process_presets", "filament_copies", "spools", "spool_history",
               "spool_prices", "cost_settings", "maintenance", "calibration_log"}
    assert set(json.loads(text)) <= allowed
    for bad in ("push", "token", "access", "secret", "password", "pin"):
        assert bad not in set(json.loads(text))
