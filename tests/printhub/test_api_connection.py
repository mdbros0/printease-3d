import pytest
from fastapi.testclient import TestClient

from fakes import IDLE, PRINTING, FakeLink
from printhub import auth, phone
from printhub.app import create_app
from printhub.config import Settings
from printhub.setup import find

@pytest.fixture
def env(tmp_path):
    link = FakeLink(IDLE)
    app = create_app(Settings(token="old", printer_host="192.168.1.5", data_dir=tmp_path), link=link)
    app.state.restarts = []
    app.state.restart = lambda: app.state.restarts.append(1)
    with TestClient(app, base_url="https://testserver") as c:
        auth.set_pin(app.state.db, "4826")
        c.post("/api/auth/login", json={"pin": "4826"})
        yield app, link, c


def test_change_the_printer_keeps_the_code_and_restarts(env, monkeypatch, tmp_path):
    app, link, c = env
    seen = []
    monkeypatch.setattr(find, "check", lambda h, code: seen.append((h, code)) or {"name": "n", "model": "m"})
    assert c.get("/api/printer-connection").json()["host"] == "192.168.1.5"
    assert c.post("/api/printer-connection", json={"host": "192.168.1.6", "code": ""}).status_code == 200
    assert seen == [("192.168.1.6", "old")] and app.state.restarts == [1]
    assert "192.168.1.6" in (tmp_path / "printer.json").read_text()


def test_not_while_printing_and_not_when_the_test_fails(env, monkeypatch, tmp_path):
    app, link, c = env

    def bad(h, code):
        raise find.SetupError("No answer")
    monkeypatch.setattr(find, "check", bad)
    r = c.post("/api/printer-connection", json={"host": "192.168.1.6"})
    assert r.status_code == 400 and r.json()["detail"] == "No answer"
    link.state = PRINTING
    assert c.post("/api/printer-connection", json={"host": "192.168.1.6"}).status_code == 409
    assert not app.state.restarts and not (tmp_path / "printer.json").exists()


def test_only_the_app_may_use_these(env, monkeypatch):
    app, link, c = env
    monkeypatch.setattr(phone, "enable", lambda port: pytest.fail("must not run"))
    c.cookies.clear()
    h = {"Authorization": f"Bearer {app.state.mcp_key}"}
    assert c.post("/api/phone", headers=h).status_code == 403
    assert c.post("/api/printer-connection", json={"host": "x"}, headers=h).status_code == 403
    assert c.get("/api/phone").status_code == 401


def test_thingiverse_token(env, monkeypatch, tmp_path):
    app, link, c = env
    monkeypatch.delenv("THINGIVERSE_TOKEN", raising=False)
    url = "/api/accounts/thingiverse"
    assert c.get(url).json() == {"connected": False}
    assert c.put(url, json={"token": "short"}).status_code == 400
    assert c.put(url, json={"token": " " + "a1" * 16 + " "}).json() == {"connected": True}
    r = c.get(url)
    assert r.json() == {"connected": True} and "a1a1" not in r.text
    assert c.delete(url).json() == {"connected": False} == c.get(url).json()
