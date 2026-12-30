"""Finding, checking and starting an update of the installed app."""
import hashlib
from dataclasses import replace

import httpx
import pytest

from fakes import IDLE, PRINTING
from printhub import desktop, update
from printhub.api import status
from test_api_library import env  # noqa: F401  (fixture)

EXE = b"installer"
GOOD = "sha256:" + hashlib.sha256(EXE).hexdigest()


def release(version="0.2.0", digest=GOOD, url=None, **more):
    name = f"PrintEase-3D-Setup-{version}.exe"
    url = url or f"https://github.com/{update.REPO}/releases/download/v{version}/{name}"
    return {"tag_name": f"v{version}", "assets": [{"name": name, "browser_download_url": url, "digest": digest}], **more}


def client(data, exe=EXE):
    def h(req):
        return httpx.Response(200, json=data) if req.url.host == "api.github.com" else httpx.Response(200, content=exe)
    return lambda: httpx.Client(transport=httpx.MockTransport(h))


def test_versions_compare_as_numbers():
    assert update.newer("0.1.10", "0.1.9") and not update.newer("0.1.9", "0.1.10")
    assert not update.newer("0.1.5", "0.1.5") and not update.newer("latest", "0.1.5") and not update.newer("9.9.9", "")


@pytest.mark.parametrize("bad", [release(digest=""), release(digest=None), release(url="https://evil.example/x.exe"), release(prerelease=True),
                                 {"tag_name": "v0.2.0"}, {"message": "Not Found"}, {"tag_name": "nightly", "assets": []}])
def test_a_release_that_cannot_be_checked_is_ignored(bad):
    assert update.parse(bad) is None


def updates(tmp_path, data, exe=EXE):
    said, ran = [], []
    return desktop.Updates(tmp_path, "0.1.5", said.append, ran.append, client(data, exe)), said, ran


def test_it_tells_once_and_installs_only_when_asked(tmp_path):
    u, said, ran = updates(tmp_path, release())
    u.check()
    u.check()
    assert len(said) == 1 and "0.2.0" in said[0] and not ran
    assert update.found(tmp_path, "0.1.5") == {"version": "0.2.0", "error": ""}
    assert update.found(tmp_path, "0.2.0") is None                    # updated since
    u._install()
    assert ran[0][0].endswith("PrintEase-3D-Setup-0.2.0.exe") and "/SILENT" in ran[0]


def test_a_changed_download_is_never_run(tmp_path):
    u, said, ran = updates(tmp_path, release(), exe=b"something else")
    u.check()
    u._install()
    assert not ran and "damaged" in said[-1] and "damaged" in update.found(tmp_path, "0.1.5")["error"]
    assert not list((tmp_path / "update").iterdir())


def test_nothing_newer_stays_quiet(tmp_path):
    u, said, _ = updates(tmp_path, release("0.1.5"))
    u.check()
    assert not said and update.found(tmp_path, "0.1.5") is None


def test_the_app_asks_the_tray_but_not_during_a_print(env, monkeypatch):  # noqa: F811
    app, c, _ = env
    asked = []
    monkeypatch.setattr(desktop, "ask_update", lambda d: asked.append(d) or True)
    monkeypatch.setattr(status, "version", lambda: "0.1.5")
    assert c.post("/api/update").status_code == 409                   # nothing newer
    update.save(app.state.settings.data_dir, "0.2.0")
    assert c.get("/api/config").json()["update"]["version"] == "0.2.0"
    app.state.link.state = PRINTING
    assert "busy" in c.post("/api/update").json()["detail"] and not asked
    app.state.link.state = replace(IDLE)
    assert c.post("/api/update").json() == {"started": True} and len(asked) == 1
    c.cookies.clear()
    assert c.post("/api/update").status_code in (401, 403) and len(asked) == 1


def test_a_failed_check_says_why_and_is_not_up_to_date(tmp_path):
    def answer(code=200, data=None, error=None):
        def h(req):
            if error:
                raise error
            return httpx.Response(code, json=data or {})
        return httpx.Client(transport=httpx.MockTransport(h))

    for c, text in ((answer(error=httpx.ConnectError("x")), "internet"), (answer(403), "limiting"), (answer(500), "500"),
                    (answer(data={"tag_name": "v0.2.0"}), "no installer")):
        with pytest.raises(update.UpdateError, match=text):
            update.check(tmp_path, "0.1.5", c)
    assert update.checked(tmp_path) is None and not update.due(tmp_path, 3600)  # tried, but no answer


def test_the_check_counts_the_time_the_pc_slept(tmp_path, monkeypatch):
    assert update.due(tmp_path, 3600)
    update.check(tmp_path, "0.1.5", client(release("0.1.5"))())
    assert update.checked(tmp_path) and not update.due(tmp_path, 3600)
    now = update.time.time()
    monkeypatch.setattr(update.time, "time", lambda: now + 3601)
    assert update.due(tmp_path, 3600)
    monkeypatch.setattr(update.time, "time", lambda: now - 9000)  # the clock was set back
    assert update.due(tmp_path, 3600)


def test_the_tray_also_tells_what_the_app_found(tmp_path):
    u, said, _ = updates(tmp_path, release())
    update.check(tmp_path, "0.1.5", client(release())())              # the app looked first
    assert u.found()["version"] == "0.2.0"
    u.tell()
    u.check()
    assert len(said) == 1


def test_check_from_the_app(env, monkeypatch):  # noqa: F811
    app, c, _ = env
    looks = []

    def look(_client):
        looks.append(1)
        if len(looks) == 3:
            raise update.UpdateError("Could not reach GitHub")
        return update.parse(release())

    monkeypatch.setattr(update, "look", look)
    monkeypatch.setattr(status, "version", lambda: "0.1.5")
    assert c.post("/api/update/check").status_code == 409              # a checkout is not updated this way
    assert c.post("/api/update/check?auto=true").json() == {"update": None, "checked": None} and not looks
    monkeypatch.setattr(status.paths, "installed", lambda: True)
    r = c.post("/api/update/check?auto=true").json()
    assert r["update"]["version"] == "0.2.0" and r["checked"] and len(looks) == 1
    c.post("/api/update/check?auto=true")
    assert len(looks) == 1                                             # looked a moment ago
    c.post("/api/update/check")
    assert len(looks) == 2                                             # the button always looks
    r = c.post("/api/update/check")
    assert r.status_code == 502 and "GitHub" in r.json()["detail"]
    app.state.settings = replace(app.state.settings, check_updates=False)
    monkeypatch.setattr(update, "due", lambda *a: True)
    c.post("/api/update/check?auto=true")
    assert len(looks) == 3                                             # switched off by the user
