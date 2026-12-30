"""First-run setup: who may use it, saving the printer, downloads that must match their hash."""
import hashlib
import io
import asyncio
import ipaddress
import json
import socket
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

from orcaslicer_mcp import orca
from printhub import auth, defaults
from printhub.config import Settings, load_settings
from printhub.db import open_db
from printhub.setup import find, tools
from printhub.setup.app import create_setup_app, needed
from printhub.setup.tools import Preparer, SetupError


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for k in ("ELEGOO_TOKEN", "ORCASLICER_PROFILES", "ORCASLICER_PATH"):
        monkeypatch.setenv(k, "")  # so anything activate() sets is undone after the test
        monkeypatch.delenv(k)
    monkeypatch.setenv("ELEGOO_TOKEN_FILE", str(tmp_path / "none"))
    monkeypatch.setattr(orca, "REPO_PROFILES", tmp_path / "no-repo-profiles")


@pytest.fixture
def env(tmp_path):
    restarts = []
    app = create_setup_app(Settings(data_dir=tmp_path), None, restart=lambda: restarts.append(1))
    with TestClient(app, base_url="http://localhost:8484", client=("127.0.0.1", 5000)) as c:
        yield app, c, restarts


def test_needed_until_printer_and_pin_are_set(tmp_path):
    s = Settings(data_dir=tmp_path)
    assert needed(s)
    s = Settings(data_dir=tmp_path, printer_host="p", token="t")
    assert needed(s)
    auth.set_pin(open_db(tmp_path / "printhub.db"), "4826")
    assert not needed(s)
    assert needed(Settings(data_dir=tmp_path, printer_host="p"))  # no access code


def test_whole_setup(env, monkeypatch, tmp_path):
    app, c, restarts = env
    monkeypatch.setattr(find, "check", lambda h, code: {"name": "My CC2", "model": "Centauri Carbon 2"})
    assert c.get("/api/auth/me").json()["code"] == "setup_needed"
    assert c.get("/api/setup").json()["printer_ok"] is False
    assert c.post("/api/setup/finish", json={"pin": "4826"}).status_code == 400  # printer first
    assert c.post("/api/setup/printer", json={"host": " 192.168.1.50 ", "code": "abc"}).json()["name"] == "My CC2"
    assert "abc" not in c.get("/api/setup").text
    assert c.post("/api/setup/finish", json={"pin": "12"}).status_code == 400
    assert not restarts
    r = c.post("/api/setup/finish", json={"pin": "4826"})
    assert r.status_code == 200 and restarts == [1]
    token = r.headers["set-cookie"].split("=", 1)[1].split(";")[0]
    assert auth.session_valid(open_db(tmp_path / "printhub.db"), token)  # already logged in to the full app
    cfg = tmp_path / "c.toml"
    cfg.write_text(f'data_dir = "{tmp_path.as_posix()}"\n', encoding="utf-8")
    s = load_settings(cfg)
    assert (s.printer_host, s.token) == ("192.168.1.50", "abc") and not needed(s)


@pytest.mark.parametrize("headers", [
    {"x-forwarded-for": "100.100.1.2"}, {"tailscale-user-login": "a@b"}, {"host": "pc.tail1234.ts.net"},
    {"host": "evil.example:8484"}, {"origin": "https://evil.example"}, {"origin": "null"},
    {"origin": "http://localhost:9999"}])
def test_only_this_pc_may_set_up(env, headers):
    _, c, restarts = env
    r = c.post("/api/setup/finish", json={"pin": "4826"}, headers=headers)
    assert r.status_code == 403 and r.json()["code"] == "setup_elsewhere" and not restarts


def test_another_computer_is_refused(tmp_path):
    app = create_setup_app(Settings(data_dir=tmp_path), None)
    c = TestClient(app, base_url="http://localhost:8484", client=("192.168.1.9", 5000))
    assert c.get("/api/setup").status_code == 403


def test_a_plain_form_from_another_site_is_refused(env):
    _, c, _ = env
    assert c.post("/api/setup/tools", content="{}", headers={"content-type": "text/plain"}).status_code == 415


# --- the printer ---------------------------------------------------------------------------------

def test_check_messages(printer_http):
    assert find.check(printer_http, "tok")["name"] == "CC2"
    with pytest.raises(SetupError, match="refused the access code"):
        find.check(printer_http, "wrong")
    with pytest.raises(SetupError, match="access code shown"):
        find.check(printer_http, "")
    with pytest.raises(SetupError, match="printer address"):
        find.check("http://x/y", "tok")
    with pytest.raises(SetupError, match="No answer"):
        find.check(f"127.0.0.1:{_free_port()}", "tok")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def printer_http():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            ok = self.headers.get("X-Token") == "tok"
            body = json.dumps({"error_code": 0, "system_info": {"sn": "S", "hostname": "CC2", "machine_model": "M"}}).encode()
            self.send_response(200 if ok else 401)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"127.0.0.1:{srv.server_port}"
    srv.shutdown()


CC2_REFUSES = b"HTTP/1.1 401 Unauthorized\r\nAccess-Control-Allow-Headers: Content-Type, X-Token\r\nContent-Length: 0\r\n\r\n"
ROUTER_PAGE = b"HTTP/1.1 200 OK\r\nContent-type: text/html\r\nContent-Length: 6\r\n\r\n<html>"
ROUTER_LOGIN = b"HTTP/1.1 401 Unauthorized\r\nWWW-Authenticate: Basic\r\nContent-Length: 0\r\n\r\n"


HERE = [ipaddress.ip_network("127.0.0.1/32")]


async def _scan(answer):
    """scan() on this PC, with a web server that gives this answer."""
    seen = []

    async def web(r, w):
        try:
            seen.append(await r.readuntil(b"\r\n\r\n"))
            w.write(answer)
            await w.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass  # only looked whether the port is open
        finally:
            w.close()
    srv = await asyncio.start_server(web, "127.0.0.1", 0)
    try:
        return await find.scan(HERE, srv.sockets[0].getsockname()[1]), seen
    finally:
        srv.close()


def test_scan_recognises_the_printer_and_sends_no_code():
    found, seen = asyncio.run(_scan(CC2_REFUSES))
    assert found == ["127.0.0.1"] and len(seen) == 1 and b"x-token" not in seen[0].lower()


@pytest.mark.parametrize("answer", [ROUTER_PAGE, ROUTER_LOGIN, b"", b"junk"])
def test_scan_skips_a_router(answer):
    assert asyncio.run(_scan(answer))[0] == []


def _discover(answers, **kw):
    """discover() against a device that gives these answers, one per question (None = stays silent)."""
    import threading
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    asked = []

    def serve():
        for a in answers:
            data, who = s.recvfrom(4096)
            asked.append(json.loads(data))
            if a is not None:
                s.sendto(a, who)
    threading.Thread(target=serve, daemon=True).start()
    try:
        return find.discover(HERE, port=s.getsockname()[1], listen=0.3, **kw), asked
    finally:
        s.close()


CC2_HERE = json.dumps({"id": 0, "result": {"host_name": "Elegoo Centauri Carbon 2", "sn": "S1", "lan_status": 1}}).encode()


def test_discover_asks_like_elegoo_and_keeps_trying():
    found, asked = _discover([CC2_HERE])
    assert found == ["127.0.0.1"] and asked == [{"id": 0, "method": 7000}]
    assert _discover([None, None, CC2_HERE])[0] == ["127.0.0.1"]  # Wi-Fi lost the first ones


@pytest.mark.parametrize("junk", [b"hello", b"[1]", b'{"result": null}', b'{"result": {"host_name": "TV"}}'])
def test_discover_ignores_other_answers(junk):
    assert _discover([junk] * 3)[0] == []


def test_find_uses_discovery_then_the_known_address_then_the_scan(monkeypatch):
    calls, answers = [], {"discover": [], "known": False}

    async def is_printer(ip, port, timeout):
        calls.append(f"known {ip}")
        return answers["known"]

    async def scan(nets):
        calls.append("scan")
        return ["10.0.0.9"]
    monkeypatch.setattr(find, "networks", lambda: HERE)
    monkeypatch.setattr(find, "discover", lambda nets, known: calls.append(f"discover {known}") or answers["discover"])
    monkeypatch.setattr(find, "_is_printer", is_printer)
    monkeypatch.setattr(find, "scan", scan)
    assert asyncio.run(find.find("10.0.0.5:80")) == ["10.0.0.9"] and calls == ["discover 10.0.0.5", "known 10.0.0.5", "scan"]
    answers["known"] = True
    assert asyncio.run(find.find("10.0.0.5")) == ["10.0.0.5"]
    answers["discover"] = ["10.0.0.7"]
    calls.clear()
    assert asyncio.run(find.find()) == ["10.0.0.7"] and calls == ["discover "]


# --- downloads -----------------------------------------------------------------------------------

def _client(handler):
    return lambda: httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


@pytest.fixture
def small_manifest(monkeypatch):
    good = json.dumps({"name": "Base", "instantiation": "false"}).encode()
    files = {"Elegoo/process/Base é.json": {"sha256": hashlib.sha256(good).hexdigest(), "size": len(good)}}
    monkeypatch.setitem(tools.MANIFEST, "files", files)
    return good


def test_profiles_are_downloaded_with_our_presets(tmp_path, small_manifest, monkeypatch):
    monkeypatch.setattr(tools, "orca_path", lambda: tmp_path / "orca-slicer.exe")
    p = Preparer(tmp_path, _client(lambda r: httpx.Response(200, content=small_manifest)))
    assert p.status()["profiles"] is False
    p.run()
    st = p.status()
    assert st["error"] == "" and st["profiles"] and not st["running"]
    assert orca.list_profiles(tmp_path / "orca-profiles", "Elegoo", "process", "Balanced") == [defaults.balanced()]
    assert not tools.stale(tmp_path)
    monkeypatch.setitem(tools.MANIFEST, "tag", "v9")  # an app update brings a new list
    assert tools.stale(tmp_path)
    p.run()
    assert not tools.stale(tmp_path)


def test_a_changed_profile_is_refused_and_the_old_ones_stay(tmp_path, small_manifest):
    old = tmp_path / "orca-profiles" / "Elegoo" / "keep.json"
    old.parent.mkdir(parents=True)
    old.write_text("{}")
    with _client(lambda r: httpx.Response(200, content=b"{}"))() as c, pytest.raises(SetupError, match="not what we expected"):
        tools.download_profiles(tmp_path, c)
    assert old.exists() and not (tmp_path / "orca-profiles.new").exists()


def test_no_internet_is_said_plainly(tmp_path, small_manifest, monkeypatch):
    monkeypatch.setattr(tools, "orca_path", lambda: None)

    def fail(r):
        raise httpx.ConnectError("no")
    p = Preparer(tmp_path, _client(fail))
    p.run()
    assert "internet" in p.status()["error"] and not p.status()["running"]


def test_orcaslicer_download_checks_the_hash(tmp_path, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("OrcaSlicer/orca-slicer.exe", "exe")
    data = buf.getvalue()
    monkeypatch.setattr(tools.platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(tools.os, "name", "nt")
    monkeypatch.setattr(tools, "ORCA_ZIPS", {"AMD64": ("a.zip", hashlib.sha256(data).hexdigest(), len(data))})
    with _client(lambda r: httpx.Response(200, content=data + b"x"))() as c, pytest.raises(SetupError, match="damaged"):
        tools.download_orca(tmp_path, c)
    assert not (tmp_path / "orcaslicer").exists() and not (tmp_path / "orcaslicer.zip").exists()
    with _client(lambda r: httpx.Response(200, content=data))() as c:
        tools.download_orca(tmp_path, c)
    tools.activate(tmp_path)
    assert orca.find_exe() == tmp_path / "orcaslicer" / "OrcaSlicer" / "orca-slicer.exe"


def test_the_shipped_list_is_complete():
    names = tools.MANIFEST["files"]
    assert len(names) > 90 and all(len(f["sha256"]) == 64 for f in names.values())
    assert any("Carbon 2 0.4 nozzle" in n for n in names) and tools.TAG in tools.RAW


def test_the_shipped_list_has_every_stock_process_and_common_filaments():
    names = {n.rsplit("/", 1)[-1] for n in tools.MANIFEST["files"]}
    for p in ("0.12mm Fine", "0.16mm Optimal", "0.20mm Standard", "0.20mm Strength", "0.24mm Draft"):
        assert f"{p} @Elegoo CC2 0.4 nozzle.json" in names
    for f in ("PLA", "PETG", "ABS", "ASA"):
        assert f"Elegoo {f} @ECC2.json" in names


def test_a_folder_we_did_not_download_is_left_alone(tmp_path):
    (tmp_path / "profiles" / "Elegoo").mkdir(parents=True)
    (tmp_path / "orca-profiles" / "Elegoo").mkdir(parents=True)
    assert not tools.stale(tmp_path)
