import pytest
from fastapi import Depends, FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from printhub import auth
from printhub.api.auth import router as auth_router
from printhub.auth import Principal, authenticate_ws, require_app, require_session
from printhub.config import Settings
from printhub.db import open_db

PIN = "4826"


@pytest.fixture
def app(tmp_path):
    a = FastAPI()
    a.state.db = open_db(tmp_path / "printhub.db")
    a.state.settings = Settings(token="t", data_dir=tmp_path)
    a.state.limiter = auth.RateLimiter()
    a.state.mcp_key = auth.load_or_create_mcp_key(tmp_path)
    auth.set_pin(a.state.db, PIN)
    a.include_router(auth_router)

    # stand-ins for routes that later tasks add, wired with the same dependencies
    @a.get("/api/status")
    def status(p: Principal = Depends(require_session)):
        return {"source": p.source}

    @a.post("/api/control/{action}")
    def control(action: str, p: Principal = Depends(require_app)):
        return {"ok": action}

    @a.get("/api/camera/stream")
    def stream(p: Principal = Depends(require_session)):
        return {"frames": True}

    @a.websocket("/ws")
    async def ws(websocket: WebSocket):
        if await authenticate_ws(websocket) is None:
            return
        await websocket.accept()
        await websocket.send_json({"hello": True})
        await websocket.close()

    return a


def client(app, ip="100.64.0.7"):
    # tailscale serve proxies from loopback and adds X-Forwarded-For
    return TestClient(app, base_url="https://testserver", headers={"X-Forwarded-For": ip},
                      client=("127.0.0.1", 50000))


def login(c, pin=PIN):
    return c.post("/api/auth/login", json={"pin": pin})


# --- PIN storage ----------------------------------------------------------------------------

def test_pin_stored_hashed(app):
    v = app.state.db.execute("select v from settings where k='pin_hash'").fetchone()[0]
    assert PIN not in v and v.startswith("scrypt$")
    assert auth.verify_pin(app.state.db, PIN) and not auth.verify_pin(app.state.db, "0000")


def test_short_pin_refused(app):
    with pytest.raises(ValueError):
        auth.set_pin(app.state.db, "12")


# --- login, cookie, session ---------------------------------------------------------------------

def test_login_sets_strict_cookie_and_opens_routes(app):
    c = client(app)
    assert c.get("/api/status").status_code == 401
    r = login(c)
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    for attr in ("ph_session=", "HttpOnly", "Secure", "SameSite=strict"):
        assert attr.lower() in cookie.lower()
    assert c.get("/api/status").json() == {"source": "app"}
    assert c.post("/api/control/light").status_code == 200


def test_session_token_stored_hashed(app):
    c = client(app)
    login(c)
    token = c.cookies.get("ph_session")
    stored = [r[0] for r in app.state.db.execute("select token_hash from sessions")]
    assert token and token not in stored and len(stored) == 1


def test_logout_ends_session(app):
    c = client(app)
    login(c)
    c.post("/api/auth/logout")
    c.cookies.clear()
    assert c.get("/api/status").status_code == 401
    assert app.state.db.execute("select count(*) from sessions").fetchone()[0] == 0


def test_forged_cookie_refused(app):
    c = client(app)
    c.cookies.set("ph_session", "made-up", domain="testserver")
    assert c.get("/api/status").status_code == 401


# --- rate limit -----------------------------------------------------------------------------------

def test_five_wrong_pins_lock_that_client_for_5_minutes(app, monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(auth.time, "monotonic", lambda: t[0])
    c = client(app, "100.64.0.7")
    for _ in range(5):
        assert login(c, "0000").status_code == 401
    assert login(c).status_code == 429  # even the right PIN while locked
    assert login(client(app, "100.64.0.8")).status_code == 200  # other client unaffected
    t[0] += 299
    assert login(c).status_code == 429
    t[0] += 2
    assert login(c).status_code == 200


def test_success_resets_failure_count(app):
    c = client(app)
    for _ in range(4):
        login(c, "0000")
    assert login(c).status_code == 200
    for _ in range(4):
        assert login(c, "0000").status_code == 401  # count restarted, not locked yet


def test_forwarded_header_ignored_from_non_loopback_peer():
    assert auth.client_ip("203.0.113.5", "100.64.0.7") == "203.0.113.5"
    assert auth.client_ip("127.0.0.1", "100.64.0.7, 10.0.0.1") == "100.64.0.7"
    assert auth.client_ip("127.0.0.1", None) == "127.0.0.1"


# --- camera stream and websocket need the same session ------------------------------------------

def test_camera_stream_requires_session(app):
    c = client(app)
    assert c.get("/api/camera/stream").status_code == 401
    login(c)
    assert c.get("/api/camera/stream").status_code == 200


def test_websocket_requires_session(app):
    c = client(app)
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()
    login(c)
    # browsers send same-origin cookies on the upgrade request; TestClient needs it spelled out
    with c.websocket_connect("/ws", headers={"cookie": f"ph_session={c.cookies.get('ph_session')}"}) as ws:
        assert ws.receive_json() == {"hello": True}


# --- MCP key -----------------------------------------------------------------------------------------

def test_mcp_key_reads_but_cannot_control(app):
    c = TestClient(app, base_url="https://testserver",
                   headers={"Authorization": f"Bearer {app.state.mcp_key}"})
    assert c.get("/api/status").json() == {"source": "mcp"}
    assert c.post("/api/control/start").status_code == 403


def test_wrong_bearer_refused(app):
    c = TestClient(app, base_url="https://testserver", headers={"Authorization": "Bearer nope"})
    assert c.get("/api/status").status_code == 401


def test_mcp_key_persisted_and_reused(tmp_path):
    k1 = auth.load_or_create_mcp_key(tmp_path)
    assert auth.load_or_create_mcp_key(tmp_path) == k1 and len(k1) >= 32
    assert (tmp_path / "mcp.key").read_text().strip() == k1


# --- CLI ---------------------------------------------------------------------------------------------

def test_cli_set_pin(tmp_path, monkeypatch):
    from printhub import __main__ as cli

    cfg = tmp_path / "printhub.toml"
    cfg.write_text(f"data_dir = '{tmp_path.as_posix()}'\n", encoding="utf-8")
    answers = iter(["9137", "9137"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
    cli.main(["--config", str(cfg), "set-pin"])
    assert auth.verify_pin(open_db(tmp_path / "printhub.db"), "9137")


def test_cli_set_pin_mismatch(tmp_path, monkeypatch):
    from printhub import __main__ as cli

    cfg = tmp_path / "printhub.toml"
    cfg.write_text(f"data_dir = '{tmp_path.as_posix()}'\n", encoding="utf-8")
    answers = iter(["9137", "9138"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
    with pytest.raises(SystemExit):
        cli.main(["--config", str(cfg), "set-pin"])
