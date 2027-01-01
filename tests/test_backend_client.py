"""The MCP's printer tools go through the PrintEase 3D backend when it runs, else straight to the printer."""

import asyncio
import json
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from orcaslicer_mcp import backend, elegoo, server

KEY = "k" * 43
STATE = {"online": True, "state": "printing", "progress": 42, "filename": "tag.gcode", "layer": 12,
         "remaining_s": 1260, "nozzle_c": 215.2, "bed_c": 54.8, "filament_detected": False,
         "total_layers": 80, "canvas": []}
FILES = [{"filename": "tag.gcode", "size": 1000, "print_time": 600, "total_filament_used": 3.2,
          "color_map": [], "thumbnail_url": "/api/files/tag.gcode/thumbnail"}]


class FakeBackend(BaseHTTPRequestHandler):
    hits: list[str] = []
    uploads: list[bytes] = []
    upload_status = 200
    offline = False

    def _reply(self, status, body):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _authed(self):
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            self._reply(401, {"detail": "log in with your PIN"})
            return False
        return True

    def do_GET(self):
        FakeBackend.hits.append(f"GET {self.path}")
        if not self._authed():
            return
        if self.path == "/api/printer/raw" and FakeBackend.offline:
            return self._reply(503, {"detail": "The printer is offline"})
        self._reply(200, {"/api/status": STATE, "/api/printer/raw": {"machine_status": {"status": 2}},
                          "/api/printer/info": {"error_code": 0, "system_info": {"sn": "S1"}}}.get(self.path, FILES))

    def do_POST(self):
        FakeBackend.hits.append(f"POST {self.path}")
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if not self._authed():
            return
        FakeBackend.uploads.append(body)
        if self.upload_status != 200:
            return self._reply(self.upload_status, {"detail": "printer is printing, upload after it finishes"})
        self._reply(200, {"uploaded": "part.gcode", "bytes": 5, "md5": "abc"})

    def log_message(self, *a):
        pass


@pytest.fixture
def direct(monkeypatch):
    """Record direct printer calls instead of making them."""
    calls = []
    monkeypatch.setattr(elegoo, "config", lambda: ("192.168.1.50", "tok"))
    monkeypatch.setattr(elegoo, "status", lambda h, t: calls.append("status") or {
        "state": "idle", "progress": 0, "file": "", "layer": 0, "remaining_s": 0, "nozzle_c": 30,
        "bed_c": 30, "filament_detected": True, "raw": {"x": 1}})
    monkeypatch.setattr(elegoo, "list_files", lambda h, t: calls.append("files") or [])
    monkeypatch.setattr(elegoo, "upload", lambda h, t, p: calls.append("upload") or {"uploaded": p.name})
    return calls


@pytest.fixture
def up(monkeypatch, tmp_path):
    FakeBackend.hits, FakeBackend.uploads, FakeBackend.upload_status = [], [], 200
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeBackend)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    (tmp_path / "mcp.key").write_text(KEY + "\n")
    monkeypatch.setattr(backend, "BASE", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setattr(backend, "KEY_FILE", tmp_path / "mcp.key")
    backend.reset()
    yield
    srv.shutdown()
    backend.reset()


@pytest.fixture
def down(monkeypatch, tmp_path):
    """A port that accepts and hangs up (a refused localhost connect takes ~2 s on Windows)."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(20)
    stop = threading.Event()

    def loop():
        s.settimeout(0.1)
        while not stop.is_set():
            try:
                c, _ = s.accept()
                c.close()
            except OSError:
                pass
    threading.Thread(target=loop, daemon=True).start()
    (tmp_path / "mcp.key").write_text(KEY)
    monkeypatch.setattr(backend, "BASE", f"http://127.0.0.1:{s.getsockname()[1]}")
    monkeypatch.setattr(backend, "KEY_FILE", tmp_path / "mcp.key")
    backend.reset()
    yield
    stop.set()
    s.close()
    backend.reset()


STATUS_KEYS = {"state", "progress", "file", "layer", "remaining_s", "nozzle_c", "bed_c", "filament_detected"}


def test_status_via_backend_makes_no_direct_call(up, direct):
    st = server.printer_status()
    assert set(st) == STATUS_KEYS
    assert st == {"state": "printing", "progress": 42, "file": "tag.gcode", "layer": 12, "remaining_s": 1260,
                  "nozzle_c": 215.2, "bed_c": 54.8, "filament_detected": False}
    assert direct == []


def test_status_falls_back_when_backend_down(down, direct):
    st = server.printer_status()
    assert set(st) == STATUS_KEYS and direct == ["status"]


def test_raw_status_and_info_use_the_apps_connection(up, direct, monkeypatch):
    monkeypatch.setattr(elegoo, "config", lambda: pytest.fail("needs no printer address of its own"))
    st = server.printer_status(raw=True)
    assert set(st) == STATUS_KEYS | {"raw"} and st["raw"] == {"machine_status": {"status": 2}} and st["state"] == "printing"
    assert server.printer_info() == {"error_code": 0, "system_info": {"sn": "S1"}}
    assert direct == []


def test_raw_status_says_when_the_printer_is_offline(up, direct, monkeypatch):
    monkeypatch.setattr(FakeBackend, "offline", True)
    with pytest.raises(elegoo.PrinterError, match="offline"):
        server.printer_status(raw=True)
    assert direct == []


def test_raw_status_and_info_go_direct_without_the_app(down, direct, monkeypatch):
    monkeypatch.setattr(elegoo, "system_info", lambda h, t: direct.append("info") or {"error_code": 0})
    assert server.printer_status(raw=True)["raw"] == {"x": 1}
    server.printer_info()
    assert direct == ["status", "info"]


def test_files_via_backend_keep_the_shape(up, direct):
    assert server.printer_files() == [{"filename": "tag.gcode", "size": 1000, "print_time_s": 600}]
    assert direct == []


def test_upload_via_backend(up, direct, tmp_path):
    f = tmp_path / "part.gcode"
    f.write_bytes(b"G28\n")
    assert server.upload_to_printer(str(f)) == {"uploaded": "part.gcode", "bytes": 5, "md5": "abc"}
    assert b'filename="part.gcode"' in FakeBackend.uploads[0] and b"G28\n" in FakeBackend.uploads[0]
    assert direct == []


def test_upload_refusal_reaches_the_client(up, direct, tmp_path):
    FakeBackend.upload_status = 409
    f = tmp_path / "part.gcode"
    f.write_bytes(b"G28\n")
    with pytest.raises(elegoo.PrinterError, match="upload after it finishes"):
        server.upload_to_printer(str(f))
    assert direct == []  # a refusal is an answer, not a reason to go around the backend


def test_availability_cached_for_30_s(up, direct, monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(backend.time, "monotonic", lambda: t[0])
    server.printer_status()
    server.printer_status()
    assert FakeBackend.hits.count("GET /api/status") == 3  # one probe + two reads
    t[0] += 31
    server.printer_status()
    assert FakeBackend.hits.count("GET /api/status") == 5


def test_wrong_key_means_direct(up, direct, tmp_path):
    (tmp_path / "mcp.key").write_text("wrong")
    backend.reset()
    server.printer_status()
    assert direct == ["status"]


def test_missing_key_means_direct(up, direct, tmp_path):
    (tmp_path / "mcp.key").unlink()
    backend.reset()
    server.printer_status()
    assert direct == ["status"]


def test_start_print_refuses_without_confirmation(up, direct, monkeypatch):
    called = []
    monkeypatch.setattr(elegoo, "start_print", lambda h, t, f, b: called.append(f) or {"started": f})
    with pytest.raises(elegoo.PrinterError, match="ask the user"):
        server.start_print("tag.gcode")
    assert called == []  # nothing reached the printer


def test_start_print_with_confirmation_starts_directly(up, direct, monkeypatch):
    called = []
    monkeypatch.setattr(elegoo, "start_print", lambda h, t, f, b: called.append((f, b)) or {"started": f})
    assert server.start_print("tag.gcode", bed_leveling=True, confirmed=True) == {"started": "tag.gcode"}
    assert called == [("tag.gcode", True)]


def test_start_print_description_says_to_ask_first():

    tool = next(t for t in asyncio.run(server.mcp.list_tools()) if t.name == "start_print")
    assert "confirmed" in tool.input_schema["properties"]
    assert "ask" in tool.description.lower()


# ---- library tools (httpx.MockTransport: no sockets)

import httpx  # noqa: E402

from orcaslicer_mcp import orca  # noqa: E402


@pytest.fixture
def mock(monkeypatch, tmp_path):
    seen, reply = [], {"status": 200, "body": {}}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(reply["status"], json=reply["body"])

    (tmp_path / "mcp.key").write_text(KEY)
    monkeypatch.setattr(backend, "KEY_FILE", tmp_path / "mcp.key")
    monkeypatch.setattr(backend, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(backend, "available", lambda: True)
    return seen, reply


def test_library_client_paths_and_bearer(mock, tmp_path):
    seen, reply = mock
    f = tmp_path / "box.stl"
    f.write_bytes(b"solid x")
    g = tmp_path / "box.gcode"
    g.write_text("G28\n")
    reply["body"] = {"model": {"id": "m1", "suggested": {"process": "P"}}, "duplicate": False}
    backend.add_model(f)
    backend.add_model(f, notes="hi")
    backend.set_suggested("m1", {"overrides": {"walls": 3}}, "n")
    backend.list_models()
    backend.register_slice(f, g, {"a": 1})
    got = [(r.method, r.url.path) for r in seen]
    assert got == [("POST", "/api/library/upload"), ("POST", "/api/library/upload"),
                   ("PUT", "/api/library/models/m1/suggested"), ("PUT", "/api/library/models/m1/suggested"),
                   ("GET", "/api/library/models"), ("POST", "/api/library/import-slice")]
    assert all(r.headers["Authorization"] == f"Bearer {KEY}" for r in seen)
    assert b'name="source"' in seen[0].content and b"claude" in seen[0].content
    assert json.loads(seen[2].content) == {"process": "P", "notes": "hi"}
    assert b"settings_json" in seen[5].content and b"G28" in seen[5].content


def test_send_slice_posts_to_printhub(mock):
    seen, reply = mock
    reply["body"] = {"filename": "box p1 abc123.gcode", "thumbnail_url": "/api/files/x/thumbnail"}
    from orcaslicer_mcp import server
    out = server.send_slice_to_printer("abc123def")
    assert [(r.method, r.url.path) for r in seen] == [("POST", "/api/slices/abc123def/send")]
    assert seen[0].headers["Authorization"] == f"Bearer {KEY}"
    assert out["filename"] == "box p1 abc123.gcode"


def test_save_filament_calibration_posts_only_measured_values(mock):
    seen, reply = mock
    reply["body"] = {"profile": {"name": "PLA – My copy"}, "log": []}
    from orcaslicer_mcp import server
    out = server.save_filament_calibration("PLA", flow=0.96, note="flow test")
    assert [(r.method, r.url.path) for r in seen] == [("POST", "/api/library/filaments/calibration")]
    assert json.loads(seen[0].content) == {"filament": "PLA", "flow": 0.96, "note": "flow test"}
    assert out["profile"]["name"] == "PLA – My copy"


def test_send_slice_needs_printhub(monkeypatch):
    monkeypatch.setattr(backend, "available", lambda: False)
    from orcaslicer_mcp import server
    with pytest.raises(Exception, match="PrintEase 3D"):
        server.send_slice_to_printer("abc")


def test_library_client_refusal(mock):
    seen, reply = mock
    reply.update(status=403, body={"detail": "nope"})
    with pytest.raises(backend.BackendRefused, match="nope"):
        backend.list_models()


def test_library_tools_refuse_when_backend_down(down):
    for call in (lambda: server.library_list_models(), lambda: server.library_add_model("x.stl"),
                 lambda: server.library_set_suggested_settings("m1", notes="n")):
        with pytest.raises(orca.OrcaError, match=r"PrintEase 3D isn't running; start it first"):
            call()


def test_library_tools_via_backend(mock, tmp_path):
    seen, reply = mock
    reply["body"] = [{"id": "m1"}]
    assert server.library_list_models() == [{"id": "m1"}]
    reply["body"] = {"id": "m1"}
    server.library_set_suggested_settings("m1", process="P", overrides={"walls": 3}, notes="n")
    assert json.loads(seen[-1].content) == {"process": "P", "overrides": {"walls": 3}, "notes": "n"}
    server.library_set_suggested_settings("m1", parts={"Lid": {"wall_loops": 6, "brim_type": None}})
    assert json.loads(seen[-1].content) == {"parts": {"Lid": {"wall_loops": 6, "brim_type": None}}}
    reply.update(status=404, body={"detail": "no such model"})
    with pytest.raises(orca.OrcaError, match="no such model"):
        server.library_set_suggested_settings("zz")


def _fake_slice(monkeypatch, tmp_path):
    g = tmp_path / "out.gcode"
    g.write_text("G28\n")
    m = tmp_path / "box.stl"
    m.write_bytes(b"solid x")
    monkeypatch.setattr(orca, "slice_model", lambda *a, **k: {"gcode": str(g), "layers": "5"})
    return m


def test_slice_model_registers_in_library(mock, monkeypatch, tmp_path):
    seen, reply = mock
    reply["body"] = {"model": {"id": "m1"}, "slice": {"id": "s1"}, "duplicate": False}
    m = _fake_slice(monkeypatch, tmp_path)
    res = server.slice_model(str(m), "Elegoo", "mach", "proc", "fil")
    assert res["library"] == {"model_id": "m1", "slice_id": "s1"} and res["gcode"]
    assert seen[-1].url.path == "/api/library/import-slice"


def test_registration_failure_never_fails_the_slice(mock, monkeypatch, tmp_path):
    seen, reply = mock
    reply.update(status=500, body={"detail": "boom"})
    m = _fake_slice(monkeypatch, tmp_path)
    res = server.slice_model(str(m), "Elegoo", "mach", "proc", "fil")
    assert "boom" in res["library_error"] and "library" not in res and res["layers"] == "5"


def test_slice_without_backend_has_no_library_keys(down, monkeypatch, tmp_path):
    m = _fake_slice(monkeypatch, tmp_path)
    res = server.slice_model(str(m), "Elegoo", "mach", "proc", "fil")
    assert "library" not in res and "library_error" not in res


def test_non_json_answer_becomes_library_error(mock, monkeypatch, tmp_path):
    seen, reply = mock
    reply["body"] = None  # httpx json=None -> "null": a 200 that is not the expected object
    m = _fake_slice(monkeypatch, tmp_path)
    res = server.slice_model(str(m), "Elegoo", "mach", "proc", "fil")
    assert "library_error" in res and res["layers"] == "5"


def test_add_model_name_gets_the_file_extension(mock, tmp_path):
    seen, reply = mock
    reply["body"] = {"model": {"id": "m1"}, "duplicate": False}
    f = tmp_path / "box.stl"
    f.write_bytes(b"solid x")
    backend.add_model(f, name="Nice box")
    assert b'filename="Nice box.stl"' in seen[0].content


def _sent_settings(request) -> dict:
    return json.loads(re.search(rb'name="settings_json"\r\n\r\n(.*?)\r\n--', request.content, re.S).group(1))


@pytest.mark.parametrize("filament, overrides, colours", [
    ("Unveil Matte PLA – White", None, ["#FFFFFF"]),
    ("Unveil Matte PLA – White", {"filament_colour": "#12ab34"}, ["#12AB34"]),
    ("Mystery PLA", None, None),   # unknown: not stored, or Print later would match it to a real grey spool
])
def test_slice_model_registers_the_filament_colour(mock, monkeypatch, tmp_path, filament, overrides, colours):
    seen, reply = mock
    reply["body"] = {"model": {"id": "m1"}, "slice": {"id": "s1"}, "duplicate": False}
    m = _fake_slice(monkeypatch, tmp_path)
    own = tmp_path / "profiles" / "Elegoo" / "filament"   # a profile whose name ends in its colour
    own.mkdir(parents=True)
    (own / "white.json").write_text(json.dumps({"name": "Unveil Matte PLA – White", "instantiation": "true"}), encoding="utf-8")
    monkeypatch.setenv("ORCASLICER_PROFILES", str(tmp_path / "profiles"))
    res = server.slice_model(str(m), "Elegoo", "mach", "proc", filament, filament_overrides=overrides)
    assert "library" in res and _sent_settings(seen[-1]).get("colours") == colours


def test_the_installed_app_never_starts_a_print(up, direct, monkeypatch):
    called = []
    monkeypatch.setattr(server.paths, "installed", lambda: True)
    monkeypatch.setattr(elegoo, "start_print", lambda *a: called.append(a))
    with pytest.raises(elegoo.PrinterError, match="start 'tag.gcode' in PrintEase 3D"):
        server.start_print("tag.gcode", confirmed=True)
    assert called == []


def test_the_ai_sees_why_the_app_refused(monkeypatch):
    def refuse(_):
        raise backend.BackendRefused("the printer is printing")
    monkeypatch.setattr(backend, "available", lambda: True)
    monkeypatch.setattr(backend, "send_slice", refuse)
    with pytest.raises(Exception, match="the printer is printing"):
        asyncio.run(server.mcp.call_tool("send_slice_to_printer", {"slice_id": "x"}))
