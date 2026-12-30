import gzip
import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from printhub import auth
from printhub.app import create_app
from printhub.cc2.http import PrinterHttp
from printhub.config import Settings
from printhub.library.store import Library
from printhub.library.worker import SliceWorker

from fakes import IDLE, PRINTING, TOKEN, FakeLink, FakePrinterHttp, start_fake_printer_http
from dataclasses import replace
OFFLINE = replace(IDLE, online=False, state="offline")
from threemf_build import Obj, Part, build_3mf

PIN = "4826"


@pytest.fixture
def env(tmp_path, monkeypatch):
    srv, host = start_fake_printer_http()
    link = FakeLink(IDLE, replies={1046: {"color_map": [{"t": 0, "color": "#FF0000", "name": "PLA"}], "size": 20}})
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path), link=link,
                     http=PrinterHttp(host, TOKEN, timeout=5))
    ex = ThreadPoolExecutor(1)
    app.state.library = Library(app.state.db, tmp_path / "library", executor=ex)

    def runner(source, info, req, plan, outdir, report=None, **kw):
        outdir.mkdir(parents=True, exist_ok=True)
        g = outdir / "a.gcode"
        g.write_text(";LAYER_CHANGE\nG1 X1 ; c\n")
        return {"gcode": str(g), "filament_g_per_tool": [1.0], "tool_changes": 0,
                "layout_changed": False}

    app.state.slicer = SliceWorker(app.state.library, lambda: [], runner)
    with TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50000)) as c:
        # the lifespan started the old worker; start the replacement on the app's loop
        c.portal.call(app.state.slicer.start)
        auth.set_pin(app.state.db, PIN)
        assert c.post("/api/auth/login", json={"pin": PIN}).status_code == 200
        yield app, c, tmp_path
        c.portal.call(app.state.slicer.stop)
    ex.shutdown()
    srv.shutdown()


def upload(c, tmp_path):
    p = build_3mf(tmp_path / "Box.3mf", [Obj(1, "box", 1, [Part(1)])], filaments=["#FF0000"])
    r = c.post("/api/library/upload", files={"file": ("Box.3mf", p.read_bytes())})
    return r.json()["model"]["id"]


def wait_done(c, sid):
    for _ in range(200):
        s = c.get(f"/api/slices/{sid}").json()
        if s["status"] in ("done", "failed", "cancelled"):
            return s
        time.sleep(0.02)
    raise AssertionError("slice did not finish")


def test_slice_route_400_for_unknown_plate(env):
    app, c, tmp = env
    mid = upload(c, tmp)
    r = c.post(f"/api/library/models/{mid}/slices", json={"plate": 7, "slots": {"1": 0}})
    assert r.status_code == 400 and "plate" in r.json()["detail"]
    assert c.post(f"/api/library/models/{mid}/slices", json={"plate": 1}).status_code == 400  # slot missing
    assert c.post("/api/library/models/nope/slices", json={}).status_code == 404



def test_slice_delete_removes_files(env, monkeypatch):
    app, c, tmp = env
    mid = upload(c, tmp)
    r = c.post(f"/api/library/models/{mid}/slices", json={"plate": 1, "slots": {"1": 0}})
    assert r.status_code == 202
    sid = r.json()["id"]
    assert wait_done(c, sid)["status"] == "done"
    assert c.get(f"/api/slices/{sid}/preview").status_code == 404  # the old gcode-preview route is gone
    assert c.delete(f"/api/slices/{sid}").status_code == 200
    assert c.get(f"/api/slices/{sid}").status_code == 404
    assert not (app.state.slicer.slice_dir(mid, sid)).exists()


def test_patch_slice_stores_bed_level(env):
    app, c, tmp = env
    mid = upload(c, tmp)
    s = app.state.library.create_slice(mid, 1, {"plate": 1, "process": "P"})
    r = c.patch(f"/api/slices/{s['id']}", json={"bed_level": True})
    assert r.status_code == 200 and r.json()["settings"] == {"plate": 1, "process": "P", "bed_level": True}
    assert c.get(f"/api/slices/{s['id']}").json()["settings"]["bed_level"] is True
    assert c.patch(f"/api/slices/{s['id']}", json={"bed_level": False}).json()["settings"]["bed_level"] is False
    for bad in ({}, {"bed_level": "yes"}, {"bed_level": True, "status": "done"}, {"status": "done"}):
        assert c.patch(f"/api/slices/{s['id']}", json=bad).status_code == 400
    assert c.patch("/api/slices/nope", json={"bed_level": True}).status_code == 404


def test_delete_slice_refused_while_running(env):
    app, c, tmp = env
    mid = upload(c, tmp)
    s = app.state.library.create_slice(mid, 1, {})
    app.state.library.update_slice(s["id"], status="running")
    assert c.delete(f"/api/slices/{s['id']}").status_code == 409


def test_defaults_prefer_suggested(env, monkeypatch):
    app, c, tmp = env
    import printhub.api.slices as api

    monkeypatch.setattr(api, "preset_values", lambda p: {"layer_height": 0.2, "sparse_infill_density": 15,
                                                         "wall_loops": 3, "supports": False})
    mid = upload(c, tmp)
    d = c.get(f"/api/library/models/{mid}/defaults?plate=1").json()
    assert d["process"] == "0.20 Balanced – PrintEase" and d["overrides"]["sparse_infill_density"] == 15
    assert "designer" in d
    app.state.library.set_suggested(mid, {"process": "T", "overrides": {"infill_pct": 40}})
    d = c.get(f"/api/library/models/{mid}/defaults").json()
    assert d["process"] == "T" and d["overrides"]["sparse_infill_density"] == 40 and d["overrides"]["wall_loops"] == 3


def test_defaults_fall_back_when_suggested_process_is_gone(env, monkeypatch):
    from orcaslicer_mcp.orca import OrcaError
    import printhub.api.slices as api

    def pd(p):
        if p == "gone":
            raise OrcaError("no profile")
        return {"layer_height": 0.2, "sparse_infill_density": 15, "wall_loops": 3, "supports": False}
    monkeypatch.setattr(api, "preset_values", pd)
    app, c, tmp = env
    mid = upload(c, tmp)
    app.state.library.set_suggested(mid, {"process": "gone"})
    d = c.get(f"/api/library/models/{mid}/defaults")
    assert d.status_code == 200 and d.json()["process"] == "0.20 Balanced – PrintEase"


def test_defaults_pick_display_for_figures(env, monkeypatch):
    import printhub.api.slices as api

    monkeypatch.setattr(api, "preset_values", lambda p: {"layer_height": 0.16 if "Display" in p else 0.2})
    app, c, tmp = env
    for name in ("Dragon Bust", "Knight statue v2", "Space Marine Head", "Anime FIGURE"):
        p = build_3mf(tmp / f"{name}.3mf", [Obj(1, name, 1, [Part(1)])], filaments=["#FF0000"])
        mid = c.post("/api/library/upload", files={"file": (f"{name}.3mf", p.read_bytes())}).json()["model"]["id"]
        assert c.get(f"/api/library/models/{mid}/defaults").json()["process"] == "0.16 Display – PrintEase", name
    mid = upload(c, tmp)                      # "Box": everyday (each file differs, so none is a duplicate)
    assert c.get(f"/api/library/models/{mid}/defaults").json()["process"] == "0.20 Balanced – PrintEase"
    p = build_3mf(tmp / "Headphone stand.3mf", [Obj(1, "stand", 1, [Part(1)])], filaments=["#FF0000"])
    mid = c.post("/api/library/upload", files={"file": ("Headphone stand.3mf", p.read_bytes())}).json()["model"]["id"]
    assert c.get(f"/api/library/models/{mid}/defaults").json()["process"] == "0.20 Balanced – PrintEase"   # whole words only
    # the designer printed it at 0.16 mm or finer: a figure too
    monkeypatch.setattr(api, "designer_overrides", lambda src: {"layer_height": 0.12})
    assert c.get(f"/api/library/models/{mid}/defaults").json()["process"] == "0.16 Display – PrintEase"
    # a saved choice always wins
    assert c.put(f"/api/library/models/{mid}/plates/1/setup", json={"process": "0.20 Balanced – PrintEase"}).status_code == 200
    assert c.get(f"/api/library/models/{mid}/defaults").json()["process"] == "0.20 Balanced – PrintEase"


PLATE_PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(50))


def done_slice(app, c, tmp):
    mid = upload(c, tmp)
    sid = c.post(f"/api/library/models/{mid}/slices", json={"plate": 1, "slots": {"1": 2}}).json()["id"]
    assert wait_done(c, sid)["status"] == "done"
    app.state.library.model_dir(mid).joinpath("plate_1.png").write_bytes(PLATE_PNG)
    return mid, sid


def test_send_uploads_and_returns_start_data(env):
    app, c, tmp = env
    mid, sid = done_slice(app, c, tmp)
    r = c.post(f"/api/slices/{sid}/send")
    assert r.status_code == 200, r.text
    body = r.json()
    name = f"Box p1 {sid[:6]}.gcode"
    assert body["file"]["filename"] == name
    assert body["file"]["color_map"] == [{"t": 0, "color": "#FF0000", "name": "PLA"}]
    assert body["slot_map"] == [{"t": 0, "canvas_id": 0, "tray_id": 2}]
    assert FakePrinterHttp.received[name] == next(app.state.slicer.slice_dir(mid, sid).glob("*.gcode")).read_bytes()
    assert app.state.library.get_slice(sid)["printer_filename"] == name
    t = c.get(body["file"]["thumbnail_url"])
    assert t.status_code == 200 and t.content == PLATE_PNG


def test_send_while_printing_keeps_slice(env):
    app, c, tmp = env
    mid, sid = done_slice(app, c, tmp)
    app.state.link.state = PRINTING
    r = c.post(f"/api/slices/{sid}/send")
    assert r.status_code == 409 and "saved" in r.json()["detail"]
    s = app.state.library.get_slice(sid)
    assert s["status"] == "done" and s["printer_filename"] is None
    assert FakePrinterHttp.received == {}


def test_send_never_starts(env):
    app, c, tmp = env
    mid, sid = done_slice(app, c, tmp)
    assert c.post(f"/api/slices/{sid}/send").status_code == 200
    assert 1020 not in [m for m, _ in app.state.link.sent]


def test_send_refuses_unfinished_and_unknown(env):
    app, c, tmp = env
    mid = upload(c, tmp)
    s = app.state.library.create_slice(mid, 1, {})
    app.state.library.update_slice(s["id"], status="running")
    assert c.post(f"/api/slices/{s['id']}/send").status_code == 409
    assert c.post("/api/slices/nope/send").status_code == 404


def test_toolpath_built_lazily_for_old_slice(env):
    app, c, tmp = env
    mid = upload(c, tmp)
    s = app.state.library.create_slice(mid, 1, {})
    d = app.state.slicer.slice_dir(mid, s["id"])
    d.mkdir(parents=True)
    (d / "plate_1.gcode").write_text("M83\n;LAYER_CHANGE\n;Z:0.2\n;HEIGHT:0.2\nG1 X0 Y0\nG1 X5 E1\n")
    app.state.library.update_slice(s["id"], status="done", stats={})
    assert not (d / "toolpath.bin.gz").exists()
    r = c.get(f"/api/slices/{s['id']}/toolpath")
    assert r.status_code == 200 and "content-encoding" not in r.headers
    assert r.headers["content-type"] == "application/octet-stream"
    assert gzip.decompress(r.content)[:4] == b"PHTP"
    assert (d / "toolpath.bin.gz").is_file()


def test_gcode_download(env):
    app, c, tmp = env
    mid, sid = done_slice(app, c, tmp)
    r = c.get(f"/api/slices/{sid}/gcode")
    assert r.status_code == 200 and r.text.startswith(";LAYER_CHANGE")
    assert r.headers["content-disposition"].startswith("attachment") and "plate_1.gcode" in r.headers["content-disposition"]
    app.state.library.update_slice(sid, printer_filename="Box p1 abc123.gcode")
    r = c.get(f"/api/slices/{sid}/gcode")
    assert "Box%20p1%20abc123.gcode" in r.headers["content-disposition"]
    assert c.get("/api/slices/nope/gcode").status_code == 404


def test_cancel_route_and_live(env):
    import threading
    app, c, tmp = env
    mid = upload(c, tmp)
    started, release = threading.Event(), threading.Event()
    app.state.slicer.runner = lambda *a, **k: (started.set(), release.wait(5), (_ for _ in ()).throw(
        __import__("printhub.library.worker", fromlist=["x"]).SliceFailed("killed")))[-1]
    sid = c.post(f"/api/library/models/{mid}/slices", json={"plate": 1, "slots": {"1": 0}}).json()["id"]
    assert started.wait(5)
    s = c.get(f"/api/slices/{sid}").json()
    assert s["status"] == "running" and s["live"]["stage"] == "preparing"
    r = c.post(f"/api/slices/{sid}/cancel")
    assert r.status_code == 200 and r.json() == {"cancelled": True}
    release.set()
    s = wait_done(c, sid)
    assert s["status"] == "cancelled" and s["error"] == "Cancelled" and s["live"] is None
    assert c.post(f"/api/slices/{sid}/cancel").json() == {"cancelled": False}
    assert c.post("/api/slices/nope/cancel").status_code == 404


def test_active_queue_lists_running_then_waiting_and_drops_cancelled(env):
    import threading
    app, c, tmp = env
    mid = upload(c, tmp)
    assert c.get("/api/slices/active").json() == []
    started, release = threading.Event(), threading.Event()

    def slow(source, info, req, plan, outdir, report=None, **k):
        started.set()
        release.wait(5)
        raise __import__("printhub.library.worker", fromlist=["x"]).SliceFailed("killed")

    app.state.slicer.runner = slow
    a = c.post(f"/api/library/models/{mid}/slices", json={"plate": 1, "process": "A", "slots": {"1": 0}}).json()["id"]
    assert started.wait(5)
    b = c.post(f"/api/library/models/{mid}/slices", json={"plate": 1, "process": "B", "slots": {"1": 0}}).json()["id"]
    rows = c.get("/api/slices/active").json()
    assert [r["id"] for r in rows] == [a, b]
    assert rows[0]["model_name"] == "Box" and rows[0]["plate"] == 1
    assert rows[0]["live"]["queue_pos"] is None and rows[1]["live"]["queue_pos"] == 1
    c.post(f"/api/slices/{b}/cancel")
    assert [r["id"] for r in c.get("/api/slices/active").json()] == [a]
    release.set()
    wait_done(c, a)
    assert c.get("/api/slices/active").json() == []


def test_send_to_an_offline_printer_fails_at_once(env):
    # it waited a minute and the phone said it couldn't reach PrintEase 3D (Dec 19)
    app, c, tmp = env
    mid, sid = done_slice(app, c, tmp)
    app.state.link.state = OFFLINE
    r = c.post(f"/api/slices/{sid}/send")
    assert r.status_code == 503 and "offline" in r.json()["detail"] and "Print later" in r.json()["detail"]
    assert FakePrinterHttp.received == {}


def test_later_plans_the_start_screen_without_sending(env):
    app, c, tmp = env
    mid, sid = done_slice(app, c, tmp)
    app.state.link.state = OFFLINE
    r = c.post(f"/api/slices/{sid}/later")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["file"]["filename"] == f"Box p1 {sid[:6]}.gcode" and b["file"]["color_map"] == [{"t": 0, "color": "#FF0000", "name": "PLA"}]
    assert b["file"]["thumbnail_url"] == f"/api/library/models/{mid}/plates/1/thumbnail"
    assert b["slot_map"] == [{"t": 0, "canvas_id": 0, "tray_id": 2}] and b["name"] == "Box"
    assert FakePrinterHttp.received == {}


def test_the_scheduler_sends_a_slice_through_the_app(env):
    app, c, tmp = env
    mid, sid = done_slice(app, c, tmp)
    import asyncio
    name = asyncio.run(app.state.scheduler.upload(sid))
    assert name == f"Box p1 {sid[:6]}.gcode" and name in FakePrinterHttp.received
    assert app.state.library.get_slice(sid)["printer_filename"] == name


def test_start_data_says_the_grams_of_each_colour(env):
    app, c, tmp = env
    mid, sid = done_slice(app, c, tmp)
    assert c.post(f"/api/slices/{sid}/later").json()["file"]["tool_grams"] == [1.0]
    sent = c.post(f"/api/slices/{sid}/send").json()["file"]
    assert sent["tool_grams"] == [1.0]


def test_model_part_and_tool_grams():
    from printhub.library.store import model_part, tool_grams
    assert model_part("Test Pyramid 4 Colors p1 a035ab.gcode") == "Test Pyramid 4 Colors"
    assert model_part("Soap p2 dish.GCODE") == "Soap p2 dish"
    assert tool_grams({"stats": {"filament_g_per_tool": [1.234, 5]}}) == [1.23, 5.0]
    assert tool_grams(None) == [] and tool_grams({"stats": {"filament_g_per_tool": ["x"]}}) == []


def test_an_stl_part_is_called_by_the_model_name(env):
    app, c, tmp = env
    app.state.db.execute("insert into models (id, name, source, sha256, ext, created, status, info_json) values (?,?,?,?,?,?,?,?)",
                         ("abcdefabcdef", "Hook", "upload", "h", "stl", "2026-12-23", "ready",
                          '{"plates": [{"index": 1, "name": "Plate 1", "objects": ["source"], "colours": [1]}]}'))
    assert app.state.library.get("abcdefabcdef")["info"]["plates"][0]["objects"] == ["Hook"]


def test_later_names_the_material_of_a_slice_without_slots(env):
    # sliced through the MCP: no slots or colours, one filament
    app, c, tmp = env
    mid, sid = done_slice(app, c, tmp)
    app.state.db.execute("update slices set tool_trays_json='[]', settings_json=?, stats_json=? where id=?",
                         ('{"filament": "Gone profile"}', '{"filament_type": "PETG", "filament_g": 3}', sid))
    assert c.post(f"/api/slices/{sid}/later").json()["file"]["color_map"] == [{"t": 0, "color": "", "name": "PETG"}]


# a 10 mm square on two layers, printed by tool 0
SQUARE = "M83\nT0\n" + "".join(f";LAYER_CHANGE\n;Z:{z}\n;TYPE:Outer wall\nG1 X100 Y100 Z{z}\nG1 X110 Y100 E1\nG1 X110 Y110 E1\n"
                               "G1 X100 Y110 E1\nG1 X100 Y100 E1\n" for z in (0.2, 0.4))


def printer_picture(app, tmp, model_id, colours, plate=1, before=None):
    """The picture `plate_thumbnail_fallback` leaves for a file on the printer."""
    from types import SimpleNamespace
    from printhub.api import files, slices
    req = SimpleNamespace(app=app)
    g = tmp / "square.gcode"
    g.write_text(SQUARE)
    png, _none = files._thumb_paths(req, "x.gcode")
    png.unlink(missing_ok=True)
    if before:
        png.parent.mkdir(parents=True, exist_ok=True)
        png.write_bytes(before)
    slices.plate_thumbnail_fallback(req, "x.gcode", model_id, plate, g, colours)
    return png.read_bytes() if png.is_file() else None


def claude_slice(app, c, tmp, settings):
    """A slice Claude registered, of a 3MF that has no picture of its own."""
    app.dependency_overrides[auth.require_session] = lambda: auth.Principal(source="mcp")
    box = build_3mf(tmp / "nopic.3mf", [Obj(1, "box", 1, [Part(1)])], filaments=["#FF0000"]).read_bytes()
    r = c.post("/api/library/import-slice", data={"settings_json": json.dumps(settings)},
               files={"model": ("Nopic.3mf", box), "gcode": ("nopic.gcode", SQUARE.encode())})
    assert r.status_code == 200, r.text
    return r.json()["model"]["id"], r.json()["slice"]["id"]


def test_single_filament_claude_slice_gets_a_printer_picture(env):
    app, c, tmp = env
    mid, sid = claude_slice(app, c, tmp, {"filament": "Unveil Matte PLA – White", "colours": ["#FFFFFF"]})
    r = c.post(f"/api/slices/{sid}/send")
    assert r.status_code == 200, r.text
    t = c.get(r.json()["file"]["thumbnail_url"])
    assert t.status_code == 200 and t.content.startswith(b"\x89PNG")


def test_a_slice_without_a_known_colour_is_drawn_in_grey(env):
    from printhub.library.thumb import render_top_view
    app, c, tmp = env
    mid = upload(c, tmp)
    got = printer_picture(app, tmp, mid, None, plate=2)      # plate 2 has no picture
    assert got == render_top_view(tmp / "square.gcode", ["#808080"])


def test_a_picture_the_printer_file_already_has_is_kept(env):
    app, c, tmp = env
    mid = upload(c, tmp)
    assert printer_picture(app, tmp, mid, ["#FFFFFF"], plate=2, before=b"own") == b"own"
    assert printer_picture(app, tmp, mid, ["#FFFFFF"], plate=1, before=b"own") == b"own"


def test_multicolour_slice_of_a_3mf_without_a_picture_keeps_its_coloured_view(env):
    from printhub.library.thumb import render_top_view
    app, c, tmp = env
    mid, _sid = claude_slice(app, c, tmp, {})
    colours = ["#FF0000", "#00FF00"]
    assert printer_picture(app, tmp, mid, colours) == render_top_view(tmp / "square.gcode", colours)
