import asyncio
from dataclasses import fields, replace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from printhub import auth
from printhub.api import status
from printhub.app import create_app
from printhub.cc2.link import PrinterError, PrinterTimeout
from printhub.cc2.state import PrinterState, Slot
from printhub.config import Settings

from fakes import IDLE, PRINTING, FakeLink

PIN = "4826"


@pytest.fixture
def env(tmp_path):
    link = FakeLink()
    app = create_app(Settings(token="t", data_dir=tmp_path), link=link)
    with TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50000)) as c:
        auth.set_pin(app.state.db, PIN)
        assert c.post("/api/auth/login", json={"pin": PIN}).status_code == 200
        yield app, link, c


def mcp_client(app):
    return TestClient(app, base_url="https://testserver",
                      headers={"Authorization": f"Bearer {app.state.mcp_key}"})


# --- lifespan -------------------------------------------------------------------------------------

def test_lifespan_starts_and_stops_the_link(tmp_path):
    link = FakeLink()
    app = create_app(Settings(token="t", data_dir=tmp_path), link=link)
    with TestClient(app):
        assert link.started and not link.stopped
    assert link.stopped


# --- status -------------------------------------------------------------------------------------

def test_status_json_has_every_printerstate_field(env):
    app, link, c = env
    j = c.get("/api/status").json()
    assert set(j) == {f.name for f in fields(PrinterState)}
    assert j["state"] == "idle" and j["nozzle_c"] == 24.5 and j["active_tray"] == [0, 3]
    assert j["canvas"][3] == {"canvas_id": 0, "tray_id": 3, "material": "PLA", "name": "PLA",
                              "color": "#898989", "status": 1}


def test_status_needs_login(env):
    app, link, c = env
    c.cookies.clear()
    assert c.get("/api/status").status_code == 401


def test_status_while_offline_still_answers(env):
    app, link, c = env
    link.state = PrinterState.offline()
    r = c.get("/api/status")
    assert r.status_code == 200 and r.json()["online"] is False


# --- control ------------------------------------------------------------------------------------

def test_control_runs_through_the_gate(env):
    app, link, c = env
    r = c.post("/api/control/light", json={"params": {"on": True}, "request_id": "r1"})
    assert r.status_code == 200 and r.json()["ok"] is True
    c.post("/api/control/light", json={"params": {"on": True}, "request_id": "r1"})
    assert link.sent == [(1029, {"power": 1})]  # de-duplicated by request_id


def test_safety_error_is_409_with_message(env):
    app, link, c = env
    r = c.post("/api/control/temps", json={"params": {"nozzle": 999}})
    assert r.status_code == 409 and "300" in r.json()["detail"]
    assert link.sent == []


def test_printer_error_is_502_with_message(env):
    app, link, c = env
    link.fail = PrinterError("printer error 1009 for method 1029")
    r = c.post("/api/control/light", json={"params": {"on": True}})
    assert r.status_code == 502 and "1009" in r.json()["detail"]


def test_timeout_is_504_and_says_outcome_unknown(env):
    app, link, c = env
    link.fail = PrinterTimeout("no answer to method 2001 within 120 s")
    r = c.post("/api/control/load", json={"params": {"tray": 3}})
    assert r.status_code == 504 and "may still be doing it" in r.json()["detail"]


def test_offline_is_503(env):
    app, link, c = env
    link.state = PrinterState.offline()
    r = c.post("/api/control/light", json={"params": {"on": True}})
    assert r.status_code == 503 and "offline" in r.json()["detail"]


def test_link_dropping_mid_request_is_503(env):
    app, link, c = env
    link.fail = PrinterError("printer offline")
    assert c.post("/api/control/light", json={"params": {"on": True}}).status_code == 503


def test_control_needs_login(env):
    app, link, c = env
    c.cookies.clear()
    assert c.post("/api/control/light", json={"params": {"on": True}}).status_code == 401
    assert link.sent == []


def test_mcp_may_toggle_light_but_not_start_heat_or_move(env):
    app, link, c = env
    m = mcp_client(app)
    assert m.post("/api/control/light", json={"params": {"on": False}}).status_code == 200
    for action, params in [("temps", {"nozzle": 0}), ("home", {}), ("jog", {"axis": "z", "mm": 1}),
                           ("start", {"filename": "a.gcode", "slot_map": []})]:
        r = m.post(f"/api/control/{action}", json={"params": params})
        assert r.status_code == 403, action
    assert link.sent == [(1029, {"power": 0})]
    assert app.state.db.execute("select count(*) from actions where source='mcp'").fetchone()[0] == 5


def test_body_may_be_omitted_for_actions_without_params(env):
    app, link, c = env
    link.state = PRINTING
    assert c.post("/api/control/pause").status_code == 200
    assert link.sent == [(1021, {})]


# --- audit -----------------------------------------------------------------------------------------

def test_actions_newest_first_with_limit(env):
    app, link, c = env
    c.post("/api/control/light", json={"params": {"on": True}})
    c.post("/api/control/light", json={"params": {"on": False}})
    rows = c.get("/api/actions?limit=2").json()
    assert [r["params"] for r in rows] == [{"on": False}, {"on": True}]
    assert c.get("/api/actions?limit=0").status_code == 422
    assert c.get("/api/actions?limit=501").status_code == 422


# --- websocket ---------------------------------------------------------------------------------------

def ws_headers(c):
    return {"cookie": f"{auth.COOKIE}={c.cookies.get(auth.COOKIE)}"}


def test_ws_sends_initial_state_then_each_change(env):
    app, link, c = env
    with c.websocket_connect("/ws", headers=ws_headers(c)) as ws:
        first = ws.receive_json()
        assert first["state"] == "idle" and first["canvas"][0]["color"] == "#FFFFFF"
        link.push(PRINTING)
        second = ws.receive_json()
        assert second["state"] == "printing" and second["progress"] == 12


def test_ws_refused_without_session(env):
    app, link, c = env
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()


def test_ws_unsubscribes_on_close(env):
    app, link, c = env
    before = len(link.subs)  # the app's own event watcher is subscribed too
    with c.websocket_connect("/ws", headers=ws_headers(c)) as ws:
        ws.receive_json()
        assert len(link.subs) == before + 1
    for _ in range(50):  # the server notices the close on its own loop
        if len(link.subs) == before:
            break
        import time
        time.sleep(0.02)
    assert len(link.subs) == before


# --- static app ----------------------------------------------------------------------------------------

def test_static_app_served_at_root_when_built(tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<h1>PrintEase 3D</h1>", encoding="utf-8")
    app = create_app(Settings(token="t", data_dir=tmp_path), link=FakeLink(), static_dir=static)
    with TestClient(app, base_url="https://testserver") as c:
        assert "PrintEase 3D" in c.get("/").text
        (static / "manifest.webmanifest").write_text("{}", encoding="utf-8")
        assert c.get("/manifest.webmanifest").headers["content-type"].startswith("application/manifest+json")
        assert c.get("/api/status").status_code == 401  # API routes still win over the mount


def test_assistant_command_only_in_the_installed_copy(env, monkeypatch):
    app, link, c = env
    assert c.get("/api/assistant").json()["command"] is None
    monkeypatch.setattr(status.paths, "installed", lambda: True)
    monkeypatch.setattr(status.sys, "executable", r"C:\App\python\PrintEase 3D.exe")
    r = c.get("/api/assistant").json()
    assert r["command"].endswith("python.exe") and r["args"] == ["-m", "orcaslicer_mcp"]
    assert "name: cc2-printing" in r["skill"] and "# My setup" in r["skill"]   # both files, ready to paste


def test_printer_info_and_raw_status_come_from_the_apps_own_connection(env):
    app, link, c = env
    link.raw = {"machine_status": {"status": 1}}
    assert c.get("/api/printer/raw").json() == link.raw
    app.state.http = type("H", (), {"system_info": lambda self: {"error_code": 0, "system_info": {"sn": "S1"}}})()
    assert c.get("/api/printer/info").json()["system_info"] == {"sn": "S1"}
    link.state = replace(link.state, online=False)
    assert c.get("/api/printer/raw").status_code == 503 and c.get("/api/printer/info").status_code == 503
    c.cookies.clear()
    assert c.get("/api/printer/raw").status_code == 401 and c.get("/api/printer/info").status_code == 401


def test_a_test_build_says_so_and_still_gets_updates(env, monkeypatch, tmp_path):
    app, link, c = env
    (tmp_path / "TEST_BUILD").write_text("Dec 30, 17:46\n", encoding="utf-8")
    monkeypatch.setattr(status, "TEST_BUILD", tmp_path / "TEST_BUILD")
    r = c.get("/api/config").json()
    assert r["test_build"] == "Dec 30, 17:46" and r["version"] == status.version()   # the version itself stays comparable


def test_config_exposes_caps_for_the_ui(env):
    app, link, c = env
    assert c.get("/api/config").json() == {"max_nozzle_c": 300, "max_bed_c": 110, "max_jog_mm": 50, "power": False, "version": status.version(), "update": None,
                                             "checked": None, "can_update": False, "test_build": None}
    c.cookies.clear()
    assert c.get("/api/config").status_code == 401


def test_shutdown_runs_every_stop_even_when_a_background_task_failed(tmp_path):
    link = FakeLink()
    app = create_app(Settings(token="t", data_dir=tmp_path), link=link)

    async def boom(_link):
        raise RuntimeError("telemetry died")

    app.state.telemetry.run = boom
    stopped = []
    orig = app.state.slicer.stop

    async def slicer_stop():
        stopped.append("slicer")
        await orig()

    app.state.slicer.stop = slicer_stop
    with TestClient(app):
        pass
    assert stopped == ["slicer"] and link.stopped
