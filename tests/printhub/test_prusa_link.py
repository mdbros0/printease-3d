"""The PC's handler for prusaslicer://login links: one click in the browser finishes the Prusa sign-in."""
import json
import os
import time

import httpx

from printhub import prusa, prusa_link

LINK = "prusaslicer://login?code=abc123"
OK = lambda r: httpx.Response(200, json={"access_token": "a", "refresh_token": "r", "expires_in": 60})  # noqa: E731


def client(handler=OK):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_start_keeps_the_secret_for_the_handler(tmp_path):
    url = prusa.start_sign_in(tmp_path)
    saved = json.loads((tmp_path / "printables_pending.json").read_text())
    assert url.startswith(prusa.AUTHORIZE_URL) and saved["verifier"] not in url


def test_the_link_signs_in_and_the_secret_is_used_once(tmp_path):
    prusa.start_sign_in(tmp_path)
    ok, message = prusa_link.handle(tmp_path, LINK, client())
    assert ok and "Signed in" in message and prusa.connected(tmp_path)
    assert not (tmp_path / "printables_pending.json").exists()
    ok, message = prusa_link.handle(tmp_path, LINK, client())
    assert not ok and "Start sign-in" in message


def test_a_link_nobody_asked_for_or_long_ago_is_ignored(tmp_path):
    sent = []
    spy = lambda r: sent.append(r) or OK(r)  # noqa: E731
    assert prusa_link.handle(tmp_path, LINK, client(spy))[0] is False
    prusa.start_sign_in(tmp_path)
    old = time.time() - 3600
    os.utime(tmp_path / "printables_pending.json", (old, old))
    assert prusa_link.handle(tmp_path, LINK, client(spy))[0] is False
    assert not sent and not prusa.connected(tmp_path)


def test_a_refusal_is_reported_not_raised(tmp_path):
    prusa.start_sign_in(tmp_path)
    refused = lambda r: httpx.Response(400, json={"error": "invalid_grant"})  # noqa: E731
    ok, message = prusa_link.handle(tmp_path, LINK, client(refused))
    assert not ok and "invalid_grant" in message


class FakeRegistry:
    """Stands in for the Windows setting, so tests never touch the real one."""

    def __init__(self, monkeypatch, value=None):
        self.value = value
        monkeypatch.setattr(prusa_link, "current", lambda: self.value)
        monkeypatch.setattr(prusa_link, "_set_command", self.set)
        monkeypatch.setattr(prusa_link, "register", lambda d: self.set(prusa_link.command(d)))
        monkeypatch.setattr(prusa_link, "unregister", lambda: self.set(None))
        monkeypatch.setattr(prusa_link, "is_ours", lambda d: self.value == prusa_link.command(d))
        monkeypatch.setattr(prusa_link, "other_program", lambda d: self.value not in (None, prusa_link.command(d)))

    def set(self, v):
        self.value = v


def test_the_link_is_borrowed_for_one_sign_in_and_given_back(tmp_path, monkeypatch):
    for before in (None, '"C:/PrusaSlicer/prusa-slicer.exe" "%1"'):
        reg = FakeRegistry(monkeypatch, before)
        prusa_link.borrow(tmp_path)
        prusa_link.borrow(tmp_path)                      # pressing Start twice must not forget the first owner
        assert reg.value == prusa_link.command(tmp_path)
        prusa.start_sign_in(tmp_path)
        assert prusa_link.handle(tmp_path, LINK, client())[0]
        assert reg.value == before


def test_giving_back_leaves_other_owners_alone(tmp_path, monkeypatch):
    reg = FakeRegistry(monkeypatch, prusa_link.command(tmp_path))
    prusa_link.borrow(tmp_path)                          # registered for good earlier
    prusa_link.give_back(tmp_path)
    assert reg.value == prusa_link.command(tmp_path)
    reg.value = "old"
    prusa_link.borrow(tmp_path)
    reg.value = "PrusaSlicer set it again"
    prusa_link.give_back(tmp_path)
    assert reg.value == "PrusaSlicer set it again"
