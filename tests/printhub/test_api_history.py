from dataclasses import replace

from printhub.cc2.link import PrinterError

from fakes import IDLE, PRINTING, FakePrinterHttp
from test_api_slices import done_slice, env  # noqa: F401  (env is a fixture)


def feed(app, c, *states):
    for s in states:
        app.state.link.state = s
        c.portal.call(app.state.history.feed, s)


def finished_print(app, c, tmp, name=None):
    """A slice sent to the printer and printed to the end; returns (model_id, slice_id, filename)."""
    mid, sid = done_slice(app, c, tmp)
    r = c.post(f"/api/slices/{sid}/send")
    assert r.status_code == 200, r.text
    fn = r.json()["file"]["filename"]
    p = replace(PRINTING, filename=fn)
    feed(app, c, p, replace(p, progress=100), IDLE)
    return mid, sid, fn


def test_history_lists_prints_newest_first(env):
    app, c, tmp = env
    mid, sid, fn = finished_print(app, c, tmp)
    feed(app, c, replace(PRINTING, filename="old.gcode", progress=3), IDLE)
    rows = c.get("/api/history").json()
    assert [r["filename"] for r in rows] == ["old.gcode", fn]
    assert rows[1]["name"] == "Box" and rows[1]["result"] == "completed" and rows[1]["slice_id"] == sid
    assert rows[0]["name"] == "old.gcode" and rows[0]["result"] == "cancelled"
    assert rows[1]["timelapse"] is None and rows[1]["snapshots"] == {}
    assert c.get("/api/history?limit=1").json()[0]["filename"] == "old.gcode"


def test_history_survives_model_delete(env):
    app, c, tmp = env
    mid, sid, fn = finished_print(app, c, tmp)
    assert c.delete(f"/api/library/models/{mid}").status_code == 200
    rows = c.get("/api/history").json()
    assert len(rows) == 1 and rows[0]["name"] == fn and rows[0]["result"] == "completed"


def test_current_and_snapshot_routes(env):
    app, c, tmp = env
    assert c.get("/api/history/current").json() is None
    feed(app, c, replace(PRINTING, filename="a.gcode"))
    cur = c.get("/api/history/current").json()
    assert cur["filename"] == "a.gcode" and cur["used_g"] == 0
    from printhub.events import Event
    c.portal.call(app.state.history.on_event, Event("first_layer_done", "t", "b", True), b"jpg")
    r = c.get(f"/api/history/{cur['id']}/snapshot/first_layer_done")
    assert r.status_code == 200 and r.content == b"jpg" and r.headers["content-type"] == "image/jpeg"
    assert c.get(f"/api/history/{cur['id']}/snapshot/finished").status_code == 404
    assert c.get(f"/api/history/{cur['id']}/snapshot/..%2Fx").status_code == 404
    assert c.get("/api/history").json()[0]["snapshots"]["first_layer_done"].endswith("/first_layer_done")


def test_timelapse_matched_by_name_and_time(env):
    app, c, tmp = env
    feed(app, c, replace(PRINTING, filename="a.gcode"), IDLE)
    from datetime import datetime
    t0 = datetime.fromisoformat(app.state.history.recent(1)[0]["started"]).timestamp()
    app.state.link.replies[1036] = {"history_task_list": [
        {"task_name": "a.gcode", "begin_time": int(t0) + 60, "time_lapse_video_url": "http://x/v1.mp4",
         "time_lapse_video_status": 2},
        {"task_name": "a.gcode", "begin_time": int(t0) - 99999, "time_lapse_video_url": "http://x/v0.mp4",
         "time_lapse_video_status": 2}]}
    tl = c.get("/api/history").json()[0]["timelapse"]
    assert tl["name"] == "v1.mp4" and tl["ready"] is True and tl["url"] == "/api/timelapses/v1.mp4"


def test_reprint_on_printer(env):
    app, c, tmp = env
    mid, sid, fn = finished_print(app, c, tmp)
    FakePrinterHttp.received.clear()
    pid = c.get("/api/history").json()[0]["id"]
    r = c.post(f"/api/history/{pid}/reprint")
    assert r.status_code == 200, r.text
    assert r.json()["file"]["filename"] == fn and r.json()["slot_map"] == [{"t": 0, "canvas_id": 0, "tray_id": 2}]
    assert not FakePrinterHttp.received  # already there: no upload


def test_reprint_reuploads_slice(env):
    app, c, tmp = env
    mid, sid, fn = finished_print(app, c, tmp)
    FakePrinterHttp.received.clear()

    def detail(params):
        if params["filename"] == fn and fn not in FakePrinterHttp.received:
            raise PrinterError("printer error 1004 for method 1046")
        return {"color_map": [{"t": 0, "color": "#FF0000", "name": "PLA"}], "size": 20}

    app.state.link.replies[1046] = detail
    pid = c.get("/api/history").json()[0]["id"]
    r = c.post(f"/api/history/{pid}/reprint")
    assert r.status_code == 200, r.text
    assert fn in FakePrinterHttp.received and r.json()["slot_map"][0]["tray_id"] == 2


def test_reprint_unknown_file_409(env):
    app, c, tmp = env
    feed(app, c, replace(PRINTING, filename="gone.gcode"), IDLE)
    app.state.link.replies[1046] = lambda params: (_ for _ in ()).throw(PrinterError("printer error 1004"))
    pid = c.get("/api/history").json()[0]["id"]
    r = c.post(f"/api/history/{pid}/reprint")
    assert r.status_code == 409 and r.json()["detail"] == "This file is no longer on the printer and wasn't sliced in PrintEase 3D"
    assert c.post("/api/history/999/reprint").status_code == 404


def test_reprint_refused_while_printing(env):
    app, c, tmp = env
    mid, sid, fn = finished_print(app, c, tmp)
    pid = c.get("/api/history").json()[0]["id"]
    app.state.link.state = replace(PRINTING, filename="x.gcode")
    assert c.post(f"/api/history/{pid}/reprint").status_code == 409


def test_reprint_never_starts(env):
    app, c, tmp = env
    mid, sid, fn = finished_print(app, c, tmp)
    pid = c.get("/api/history").json()[0]["id"]
    assert c.post(f"/api/history/{pid}/reprint").status_code == 200
    assert 1020 not in [m for m, _ in app.state.link.sent]


def test_start_action_notes_slot_map(env):
    app, c, tmp = env
    sm = [{"t": 0, "canvas_id": 0, "tray_id": 2}]
    r = c.post("/api/control/start", json={"params": {"filename": "a.gcode", "slot_map": sm}})
    assert r.status_code == 200, r.text
    feed(app, c, replace(PRINTING, filename="a.gcode"))
    assert c.get("/api/history").json()[0]["slot_map"] == sm


def test_failed_start_forgets_the_slot_map(env):
    app, c, tmp = env
    app.state.link.state = replace(PRINTING, filename="x.gcode")  # start refused while printing
    r = c.post("/api/control/start", json={"params": {"filename": "a.gcode", "slot_map": [{"t": 0, "canvas_id": 0, "tray_id": 2}]}})
    assert r.status_code == 409
    assert app.state.history._note is None


def test_reupload_uses_plate_thumbnail(env):
    app, c, tmp = env
    mid, sid, fn = finished_print(app, c, tmp)
    from printhub.api import files
    from types import SimpleNamespace
    req = SimpleNamespace(app=app)
    png_path, _ = files._thumb_paths(req, fn)
    png_path.unlink(missing_ok=True)
    FakePrinterHttp.received.clear()

    def detail(params):
        if fn not in FakePrinterHttp.received:
            raise PrinterError("printer error 1004 for method 1046")
        return {"color_map": [], "size": 20}

    app.state.link.replies[1046] = detail
    pid = c.get("/api/history").json()[0]["id"]
    assert c.post(f"/api/history/{pid}/reprint").status_code == 200
    assert png_path.read_bytes().startswith(b"\x89PNG")


def test_snapshot_failure_does_not_block_push_nor_vice_versa(env, monkeypatch):
    app, c, tmp = env
    calls = []

    async def bad_history(event, snap):
        raise OSError("disk full")

    async def notify(event, snap):
        calls.append(event.kind)

    monkeypatch.setattr(app.state.history, "on_event", bad_history)
    monkeypatch.setattr(app.state.push, "notify", notify)
    p = replace(PRINTING, layer=1)
    app.state.link.push(p)
    app.state.link.push(replace(p, layer=2))
    import time
    for _ in range(100):
        if "first_layer_done" in calls:
            break
        time.sleep(0.05)
    assert "first_layer_done" in calls  # history raised for every event, push still went out


def test_start_note_only_for_app_valid_shape_and_kept_on_timeout(env, monkeypatch):
    from printhub.cc2.link import PrinterTimeout
    app, c, tmp = env
    # a malformed slot_map is ignored, not a 500
    r = c.post("/api/control/start", json={"params": {"filename": "a.gcode", "slot_map": ["x"]}})
    assert r.status_code != 500 and app.state.history._note is None
    # a timeout keeps the note: the print may have started
    async def timeout(*a, **k):
        raise PrinterTimeout("slow")
    monkeypatch.setattr(app.state.gate, "run", timeout)
    sm = [{"t": 0, "canvas_id": 0, "tray_id": 2}]
    r = c.post("/api/control/start", json={"params": {"filename": "a.gcode", "slot_map": sm}})
    assert r.status_code == 504 and app.state.history._note is not None


def test_timelapse_matched_when_printer_clock_is_hours_ahead(env):
    app, c, tmp = env
    from datetime import datetime
    for _ in range(2):
        feed(app, c, replace(PRINTING, filename="a.gcode"), IDLE)
    rows = app.state.history.recent(5)
    ahead = 8 * 3600  # factory China Standard Time
    app.state.link.replies[1036] = {"history_task_list": [
        {"task_name": "a.gcode", "begin_time": int(datetime.fromisoformat(r["started"]).timestamp()) + ahead + 30,
         "time_lapse_video_url": f"http://x/v{i}.mp4", "time_lapse_video_status": 2} for i, r in enumerate(rows)]}
    got = [r["timelapse"] and r["timelapse"]["name"] for r in c.get("/api/history").json()]
    assert None not in got  # both rows start within the same second here, so only "matched at all" is checked


def test_rate_a_print_and_rate_again(env):
    app, c, tmp = env
    finished_print(app, c, tmp)
    pid = c.get("/api/history").json()[0]["id"]
    assert c.get("/api/history").json()[0]["outcome"] is None
    r = c.put(f"/api/history/{pid}/outcome", json={"outcome": "problem", "tags": ["stringing", "warping"], "note": "corner lifted"})
    assert r.status_code == 200 and r.json()["tags"] == ["stringing", "warping"]
    row = c.get("/api/history").json()[0]
    assert row["outcome"]["outcome"] == "problem" and row["outcome"]["note"] == "corner lifted"
    c.put(f"/api/history/{pid}/outcome", json={"outcome": "good", "tags": ["stringing"]})
    assert c.get("/api/history").json()[0]["outcome"]["tags"] == []   # good keeps no tags
    assert c.delete(f"/api/history/{pid}/outcome").json() == {"ok": True}
    assert c.get("/api/history").json()[0]["outcome"] is None


def test_rating_is_refused_for_bad_input_open_and_unknown_prints(env):
    app, c, tmp = env
    feed(app, c, replace(PRINTING, filename="a.gcode"))
    open_id = c.get("/api/history/current").json()["id"]
    assert c.put(f"/api/history/{open_id}/outcome", json={"outcome": "good"}).status_code == 409
    feed(app, c, IDLE)
    assert c.put(f"/api/history/{open_id}/outcome", json={"outcome": "meh"}).status_code == 422
    assert c.put(f"/api/history/{open_id}/outcome", json={"outcome": "problem", "tags": ["rust"]}).status_code == 422
    assert c.put(f"/api/history/{open_id}/outcome", json={"outcome": "good", "note": "x" * 501}).status_code == 422
    assert c.put("/api/history/9999/outcome", json={"outcome": "good"}).status_code == 404
    assert c.get("/api/history").json()[0]["outcome"] is None
