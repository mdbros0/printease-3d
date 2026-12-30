from dataclasses import replace

from printhub.cc2.link import PrinterError
from printhub.events import Event, queue_note

from fakes import IDLE, PRINTING, FakePrinterHttp
from test_api_history import feed, finished_print
from test_api_slices import done_slice, env  # noqa: F401  (env is a fixture)

MAP = [{"t": 0, "canvas_id": 0, "tray_id": 1}]


def test_add_list_reorder_remove(env):
    app, c, tmp = env
    mid, sid = done_slice(app, c, tmp)
    a = c.post("/api/queue", json={"slice_id": sid, "slot_map": MAP, "timelapse": True, "bed_level": False}).json()
    assert a["label"].startswith("Box") and a["slot_map"] == MAP and a["timelapse"] is True and a["bed_level"] is False
    b = c.post("/api/queue", json={"filename": "tag.gcode", "slot_map": []}).json()
    assert b["label"] == "tag" and b["bed_level"] is True
    assert [e["id"] for e in c.get("/api/queue").json()["entries"]] == [a["id"], b["id"]]
    assert c.patch(f"/api/queue/{b['id']}", json={"position": 0}).status_code == 200
    assert [e["id"] for e in c.get("/api/queue").json()["entries"]] == [b["id"], a["id"]]
    assert c.delete(f"/api/queue/{b['id']}").status_code == 200
    assert c.delete(f"/api/queue/{b['id']}").status_code == 404
    assert app.state.queue.next_label() == a["label"]


def test_bad_entries_are_refused(env):
    app, c, tmp = env
    assert c.post("/api/queue", json={}).status_code == 422
    assert c.post("/api/queue", json={"slice_id": "nope"}).status_code == 404
    assert c.post("/api/queue", json={"slice_id": "x", "filename": "y.gcode"}).status_code == 422
    assert c.post("/api/queue", json={"filename": "a.gcode", "slot_map": [{"t": 0, "tray_id": 9}]}).status_code == 422
    assert c.post("/api/queue", json={"filename": "../a.gcode"}).status_code == 422


def test_prepare_a_slice_entry_uploads_and_keeps_its_choices(env):
    app, c, tmp = env
    mid, sid = done_slice(app, c, tmp)
    e = c.post("/api/queue", json={"slice_id": sid, "slot_map": MAP, "timelapse": True, "bed_level": False}).json()
    FakePrinterHttp.received.clear()
    r = c.post(f"/api/queue/{e['id']}/prepare")
    assert r.status_code == 200, r.text
    body = r.json()
    assert FakePrinterHttp.received and body["slot_map"] == MAP
    assert body["timelapse"] is True and body["bed_level"] is False and body["queue_id"] == e["id"]
    assert c.get("/api/queue").json()["entries"]       # preparing never removes; starting does (the app deletes it)


def test_prepare_refused_while_printing_or_file_gone(env):
    app, c, tmp = env
    e = c.post("/api/queue", json={"filename": "gone.gcode"}).json()
    app.state.link.replies[1046] = lambda params: (_ for _ in ()).throw(PrinterError("printer error 1004"))
    r = c.post(f"/api/queue/{e['id']}/prepare")
    assert r.status_code == 409 and "no longer on the printer" in r.json()["detail"]
    feed(app, c, replace(PRINTING, filename="other.gcode"))
    assert c.post(f"/api/queue/{e['id']}/prepare").status_code == 409
    assert c.post("/api/queue/999/prepare").status_code == 404


def test_queue_lists_the_last_print_to_rate(env):
    app, c, tmp = env
    finished_print(app, c, tmp)
    last = c.get("/api/queue").json()["last_print"]
    assert last["name"] == "Box" and last["rated"] is False
    feed(app, c, IDLE)


def test_finished_push_names_the_next_job():
    e = Event("finished", "Print finished", "chota_2 is done", snapshot=True, url="/#library/history/4")
    out = queue_note(e, "chota_3")
    assert out.body == "Done: chota_2. Up next: chota_3 — clear the bed, then tap Start" and out.url == "/#printer"
    assert queue_note(e, None) is e
    other = Event("paused", "Paused", "x")
    assert queue_note(other, "chota_3") is other
