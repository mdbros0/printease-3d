from test_api_history import feed, finished_print  # noqa: F401
from test_api_slices import env  # noqa: F401  (env is a fixture)


def test_spool_price_round_trip_and_validation(env):
    app, c, tmp = env
    sid = c.post("/api/spools", json={"name": "Black", "material": "PLA", "colour": "#000000", "start_g": 1000}).json()["id"]
    assert c.patch(f"/api/spools/{sid}", json={"price": 22.5}).status_code == 200
    assert next(s for s in c.get("/api/spools").json()["spools"] if s["id"] == sid)["price"] == 22.5
    assert c.patch(f"/api/spools/{sid}", json={"price": -1}).status_code == 400
    assert c.patch(f"/api/spools/{sid}", json={"price": None}).status_code == 200
    assert next(s for s in c.get("/api/spools").json()["spools"] if s["id"] == sid)["price"] is None


def test_finished_print_gets_a_cost_and_stats_count_it(env):
    app, c, tmp = env
    assert c.put("/api/stats/settings", json={"fallback_per_kg": 25.0, "currency": "£"}).json()["currency"] == "£"
    assert c.put("/api/stats/settings", json={"watts": -3}).status_code == 422
    finished_print(app, c, tmp)
    row = c.get("/api/history").json()[0]
    assert row["cost"] is not None and row["cost"]["currency"] == "£" and row["cost"]["estimate"] is True
    s = c.get("/api/stats?range=all").json()
    assert s["prints"] == 1 and s["completed"] == 1 and s["currency"] == "£"
    assert s["top_models"] == [{"name": "Box", "prints": 1}]
    assert c.get("/api/stats?range=week").status_code == 422


def test_backfill_route_prices_past_prints(env):
    app, c, tmp = env
    r = c.post("/api/stats/backfill")
    assert r.status_code == 200 and set(r.json()) == {"priced", "unpriced"}


def _past(app, name, n=1, slice_id=None):
    for _ in range(n):
        app.state.db.execute("insert into prints (slice_id, printer_filename, started, ended, result, progress) values (?,?,?,?,?,?)",
                             (slice_id, name, "2026-12-20T10:00:00", "2026-12-20T11:00:00", "completed", 100))


def test_printed_most_adds_up_slices_of_one_model_even_after_it_is_deleted(env):
    app, c, tmp = env
    for i in range(12):   # more one-off files than the list holds, all before the one printed most
        _past(app, f"once {i}.gcode")
    for id6 in ("a035ab", "b1c2d3", "00ff11"):
        _past(app, f"Pyramid p1 {id6}.gcode")
    top = c.get("/api/stats?range=all").json()["top_models"]
    assert top[0] == {"name": "Pyramid", "prints": 3}
    assert len(top) == 10 and top[1]["name"] == "once 0"
