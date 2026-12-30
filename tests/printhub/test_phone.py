import subprocess

import pytest

from printhub import phone

HOST = "pc.tail1.ts.net"
RUNNING = {"BackendState": "Running", "Self": {"DNSName": HOST + "."}}


@pytest.fixture
def ts(monkeypatch):
    s = {"status": RUNNING, "serve": {}, "exe": "tailscale"}
    monkeypatch.setattr(phone, "exe", lambda: s["exe"])
    monkeypatch.setattr(phone, "_json", lambda *a: s["status"] if a[0] == "status" else s["serve"])
    return s


def proxy(to):
    return {"Web": {f"{HOST}:443": {"Handlers": {"/": {"Proxy": to}}}}}


def test_steps(ts):
    assert phone.status(8484)["step"] == "enable"
    ts["serve"] = proxy("http://127.0.0.1:8484")
    r = phone.status(8484)
    assert r["step"] == "ready" and r["url"] == f"https://{HOST}/"
    assert len(r["qr"]) == len(r["qr"][0]) >= 21 and set("".join(r["qr"])) == {"0", "1"}
    ts["status"] = {"BackendState": "NeedsLogin", "AuthURL": "https://login.tailscale.com/a/x"}
    assert phone.status(8484) == {"step": "login", "url": "https://login.tailscale.com/a/x"}
    ts["exe"] = None
    assert phone.status(8484)["step"] == "install"


def test_an_address_another_program_uses_is_never_taken_over(ts, monkeypatch):
    ts["serve"] = proxy("http://127.0.0.1:3000")
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("must not run"))
    assert phone.enable(8484)["step"] == "busy"


class Proc:
    def __init__(self, out, code, hang=False):
        self.out, self.returncode, self.hang = out, code, hang

    def communicate(self, timeout=None):
        if self.hang and timeout:
            raise subprocess.TimeoutExpired("x", timeout)
        return self.out, None

    def kill(self):
        pass


def test_enable(ts, monkeypatch):
    seen = []

    def run(proc, then=None):
        def popen(cmd, **k):
            seen.append(cmd)
            if then:
                ts["serve"] = then
            return proc
        monkeypatch.setattr(subprocess, "Popen", popen)
    run(Proc("Serve is not enabled. Visit:\n https://login.tailscale.com/f/serve?node=n\n", -9, hang=True))
    assert phone.enable(8484) == {"step": "allow", "url": "https://login.tailscale.com/f/serve?node=n"}
    run(Proc("boom", 1))
    with pytest.raises(phone.PhoneError, match="boom"):
        phone.enable(8484)
    run(Proc("ok", 0), proxy("http://127.0.0.1:8484"))
    assert phone.enable(8484)["step"] == "ready"
    assert all(c == ["tailscale", "serve", "--bg", "8484"] for c in seen)  # never funnel


def test_removing_the_app_switches_off_only_its_own_address(ts, monkeypatch):
    ran = []
    monkeypatch.setattr(phone, "_run", lambda *a, **k: ran.append(a) or "")
    assert not phone.disable(8484)                      # never switched on
    ts["serve"] = proxy("http://127.0.0.1:3000")
    assert not phone.disable(8484)                      # another program's
    ts["serve"] = proxy("http://127.0.0.1:8484")
    ts["serve"]["Web"][f"{HOST}:443"]["Handlers"]["/ha"] = {"Proxy": "http://127.0.0.1:8123"}
    assert not phone.disable(8484) and ran == []        # shared with another program
    ts["serve"] = proxy("http://127.0.0.1:8484")
    assert phone.disable(8484) and ran == [("serve", "--https=443", "off")]
