import json

import pytest

from printhub.library.estimates import seconds
from test_api_history import feed, finished_print  # noqa: F401
from test_api_slices import env  # noqa: F401  (env is a fixture)


@pytest.mark.parametrize("text,secs", [("1d 2h 3m 4s", 93784), ("36m 1s", 2161), (600, 600), ("", None), (None, None), ("soon", None)])
def test_slicer_time_in_seconds(text, secs):
    assert seconds(text) == secs


def _set_estimate(app, sid, text):
    st = json.loads(app.state.db.execute("select stats_json from slices where id=?", (sid,)).fetchone()[0] or "{}")
    app.state.db.execute("update slices set stats_json=? where id=?", (json.dumps({**st, "estimated_time": text}), sid))


def _past(app, estimate, ended, result="completed", when="2026-12-20"):
    cur = app.state.db.execute("insert into prints (printer_filename, started, ended, result, progress) values (?,?,?,?,?)",
                               ("x.gcode", f"{when}T10:00:00", f"{when}T{ended}", result, 100))
    if estimate:
        app.state.db.execute("insert into print_estimates (print_id, seconds) values (?,?)", (cur.lastrowid, estimate))


def test_the_estimate_is_kept_with_the_print_after_the_model_is_deleted(env):
    app, c, tmp = env
    mid, sid, _ = finished_print(app, c, tmp)
    before = c.get("/api/history").json()[0]["estimated_s"]
    app.state.db.execute("delete from print_estimates")   # a print from before estimates were kept
    _set_estimate(app, sid, "1h 36m 58s")
    assert before != 5818 and c.get("/api/history").json()[0]["estimated_s"] == 5818   # read from its slice
    app.state.estimates.backfill()
    _set_estimate(app, sid, "9h")                         # what is kept does not change
    app.state.estimates.backfill()
    assert c.delete(f"/api/library/models/{mid}").status_code == 200
    assert c.get("/api/history").json()[0]["estimated_s"] == 5818


def test_a_file_from_elsewhere_uses_the_printers_print_time(env):
    app, c, tmp = env
    asked = []

    async def detail(filename):
        asked.append(filename)
        return {"print_time": 754}
    app.state.estimates.detail = detail
    row = {"id": 77, "slice_id": None, "filename": "orca.gcode", "result": "completed"}
    c.portal.call(app.state.estimates.on_print_finished, row)
    assert app.state.estimates.of(77) == 754

    async def broken(filename):
        raise RuntimeError("offline")
    app.state.estimates.detail = broken
    c.portal.call(app.state.estimates.on_print_finished, {**row, "id": 78})
    assert app.state.estimates.of(78) is None and asked == ["orca.gcode"]


def test_stats_compare_only_finished_prints_that_have_an_estimate(env):
    app, c, tmp = env
    assert c.get("/api/stats?range=all").json()["timing"] is None
    _past(app, 3000, "11:00:00")                      # 10 min longer
    _past(app, 3300, "11:00:00")                      # 5 min longer
    _past(app, 3600, "13:00:00")                      # a long pause: 2 h longer, must not move the usual difference much
    _past(app, 3600, "10:01:00", result="cancelled")
    _past(app, None, "11:00:00")
    _past(app, 60, "11:00:00", when="2020-01-01")     # outside 12 months
    assert c.get("/api/stats?range=12m").json()["timing"] == {"prints": 3, "estimated_s": 9900, "actual_s": 18000, "usual_diff_s": 600}
    assert c.get("/api/stats?range=all").json()["timing"]["prints"] == 4


def test_the_usual_extra_time_needs_enough_prints_and_drives_finish_by(env):
    from datetime import datetime, timedelta, timezone
    app, c, tmp = env
    for _ in range(4):
        _past(app, 3000, "11:00:00")                  # 10 min longer
    assert c.get("/api/stats/extra").json() == {"seconds": 600, "prints": 0}      # the default
    _past(app, 3600, "13:00:00")                      # one long pause does not count much
    for _ in range(20):
        _past(app, 2700, "11:00:00")                  # lately 15 min longer: only the newest 20 count
    assert c.get("/api/stats/extra").json() == {"seconds": 900, "prints": 20}
    now = datetime(2030, 1, 1, 22, 0, tzinfo=timezone.utc)
    job = app.state.scheduler.schedule({"slice_id": "x", "slot_map": []}, finish_at=now + timedelta(hours=4), duration_s=7200,
                                       bed_clear=True, now=now)
    assert datetime.fromisoformat(job["start_at"]) == now + timedelta(hours=1, minutes=45)


def test_prints_that_beat_the_estimate_never_shorten_the_plan(env):
    app, c, tmp = env
    for _ in range(5):
        _past(app, 7200, "11:00:00")
    assert c.get("/api/stats/extra").json() == {"seconds": 0, "prints": 5}
