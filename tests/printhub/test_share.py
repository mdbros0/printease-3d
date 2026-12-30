"""Camera share links: the share store, the public view-only server and the app's routes for it."""

import asyncio
import threading
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from printhub import auth
from printhub.app import create_app
from printhub.config import Settings
from printhub.db import open_db
from printhub.share import MAX_VIEWERS, Shares, frames
from printhub.share_server import create_share_app

from fakes import IDLE, PRINTING, FakeLink

PIN = "4826"
JPEG = b"\xff\xd8fake\xff\xd9"


class FakeCamera:
    def __init__(self):
        self.watching = 0

    async def start(self):
        pass

    async def stop(self):
        pass

    async def subscribe(self):
        self.watching += 1
        try:
            while True:
                await asyncio.sleep(0.01)
                yield JPEG
        finally:
            self.watching -= 1


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def store(tmp_path):
    link, clock = FakeLink(PRINTING), Clock()
    return Shares(open_db(tmp_path / "x.db"), lambda: link.state, clock=clock), link, clock


# --- the store -------------------------------------------------------------------------------------

def test_token_is_long_and_random(store):
    shares = store[0]
    a = shares.create("1h").token
    b = shares.create("1h").token
    assert a != b and len(a) >= 40


@pytest.mark.parametrize("duration, seconds", [("1h", 3600), ("24h", 86400)])
def test_a_link_expires_after_its_time(store, duration, seconds):
    shares, _, clock = store
    t = shares.create(duration).token
    clock.t += seconds - 1
    assert shares.alive(t)
    clock.t += 2
    assert not shares.alive(t) and shares.current() is None


def test_print_link_ends_with_the_print_and_stays_ended(store):
    shares, link, clock = store
    t = shares.create("print").token
    clock.t += 30 * 3600  # a long print outlives the 24 h option
    link.state = replace(PRINTING, state="paused")
    assert shares.alive(t)
    link.state = IDLE
    shares.feed(link.state)
    link.state = PRINTING  # the same file printed again must not revive it
    assert not shares.alive(t)


def test_print_link_ends_when_another_file_prints(store):
    shares, link, _ = store
    t = shares.create("print").token
    link.state = replace(PRINTING, filename="b.gcode")
    assert not shares.alive(t)


def test_printer_dropping_offline_does_not_end_a_print_link(store):
    shares, link, _ = store
    t = shares.create("print").token
    link.state = replace(PRINTING, online=False, state="offline", filename=None)
    shares.feed(link.state)
    assert shares.alive(t)


def test_print_link_needs_a_running_print(store):
    shares, link, _ = store
    link.state = IDLE
    with pytest.raises(ValueError):
        shares.create("print")


def test_timed_link_survives_the_print_ending(store):
    shares, link, _ = store
    t = shares.create("1h").token
    link.state = IDLE
    shares.feed(link.state)
    assert shares.alive(t)


def test_a_link_survives_a_restart(tmp_path):
    t = Shares(open_db(tmp_path / "x.db"), lambda: IDLE).create("1h").token
    assert Shares(open_db(tmp_path / "x.db"), lambda: IDLE).alive(t)


def test_a_new_link_replaces_the_old_one(store):
    shares = store[0]
    old = shares.create("1h").token
    new = shares.create("24h").token
    assert not shares.alive(old) and shares.current().token == new


def test_stop_cuts_a_viewer_even_while_the_camera_sends_nothing(store):
    shares = store[0]
    t = shares.create("1h").token

    class Silent(FakeCamera):
        async def subscribe(self):
            self.watching += 1
            try:
                await asyncio.sleep(3600)
                yield JPEG
            finally:
                self.watching -= 1

    async def main():
        cam = Silent()
        gen = frames(shares, cam, t)
        task = asyncio.create_task(anext(gen, None))
        await asyncio.sleep(0.1)
        shares.stop()
        assert await asyncio.wait_for(task, 2) is None
        assert cam.watching == 0

    asyncio.run(main())


# --- the public server -------------------------------------------------------------------------------

@pytest.fixture
def env(tmp_path):
    link, cam = FakeLink(PRINTING), FakeCamera()
    app = create_app(Settings(token="t", data_dir=tmp_path), link=link, camera=cam)
    with TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50000)) as c:
        auth.set_pin(app.state.db, PIN)
        assert c.post("/api/auth/login", json={"pin": PIN}).status_code == 200
        public = TestClient(create_share_app(app.state), client=("127.0.0.1", 50001))
        yield app, link, c, public


def stop_soon(app, after=0.3):
    t = threading.Timer(after, app.state.shares.stop)
    t.start()
    return t


def test_viewer_page_status_and_video(env):
    app, link, _, public = env
    link.state = replace(PRINTING, layer=5, total_layers=100, remaining_s=600, nozzle_c=215.0)
    t = app.state.shares.create("1h").token
    page = public.get(f"/s/{t}")
    assert page.status_code == 200 and "<img" in page.text
    assert page.headers["referrer-policy"] == "no-referrer" and page.headers["cache-control"] == "no-store"
    assert public.get(f"/s/{t}/status").json() == {
        "printing": True, "paused": False, "filename": "a.gcode", "progress": 12,
        "remaining_s": 600, "layer": 5, "total_layers": 100}  # nothing else: no temperatures
    stop_soon(app)
    video = public.get(f"/s/{t}/stream")  # ends only because sharing stopped
    assert video.status_code == 200 and JPEG in video.content
    assert video.headers["content-type"].startswith("multipart/x-mixed-replace")
    assert app.state.shares.viewers == 0


def test_status_shows_no_file_when_not_printing(env):
    app, link, _, public = env
    t = app.state.shares.create("1h").token
    link.state = IDLE
    j = public.get(f"/s/{t}/status").json()
    assert j["printing"] is False and j["filename"] is None and j["progress"] is None


@pytest.mark.parametrize("path", [
    "/", "/index.html", "/api/status", "/api/config", "/api/auth/login", "/api/camera/stream",
    "/api/camera/snapshot.jpg", "/api/share", "/api/files", "/api/control/light", "/ws", "/docs",
    "/openapi.json", "/s", "/s/",
])
def test_public_server_has_nothing_else(env, path):
    app, _, _, public = env
    app.state.shares.create("1h")
    for method in ("GET", "POST", "DELETE"):
        r = public.request(method, path, headers={"Authorization": f"Bearer {app.state.mcp_key}"})
        assert r.status_code == 404, (method, path)


def test_public_routes_are_only_the_three_share_reads(env):
    public = env[3]
    assert sorted((r.path, tuple(sorted(r.methods))) for r in public.app.routes) == [
        ("/s/{token}", ("GET", "HEAD")), ("/s/{token}/status", ("GET", "HEAD")),
        ("/s/{token}/stream", ("GET", "HEAD"))]


def test_a_wrong_token_gets_nothing(env):
    app, _, _, public = env
    app.state.shares.create("1h")
    for tail in ("", "/status", "/stream"):
        r = public.get(f"/s/nope{tail}")
        assert r.status_code == 404 and r.content == b""


def test_a_stopped_link_says_the_stream_has_ended(env):
    app, _, _, public = env
    t = app.state.shares.create("1h").token
    app.state.shares.stop()
    page = public.get(f"/s/{t}")
    assert page.status_code == 410 and "This stream has ended" in page.text and "<img" not in page.text
    assert public.get(f"/s/{t}/status").status_code == 410
    assert public.get(f"/s/{t}/stream").status_code == 410


def test_an_expired_link_is_refused(env):
    app, _, _, public = env
    t = app.state.shares.create("1h").token
    app.state.db.execute("update shares set expires=0")
    assert public.get(f"/s/{t}/stream").status_code == 410
    assert public.get(f"/s/{t}/status").status_code == 410


def test_only_five_can_watch(env):
    app, _, _, public = env
    t = app.state.shares.create("1h").token
    app.state.shares.viewers = MAX_VIEWERS
    assert MAX_VIEWERS == 5 and public.get(f"/s/{t}/stream").status_code == 503
    assert app.state.shares.viewers == MAX_VIEWERS


def test_guessing_is_throttled_per_visitor(env):
    app, _, _, public = env
    t = app.state.shares.create("1h").token
    guesser = {"X-Forwarded-For": "203.0.113.9"}
    codes = [public.get(f"/s/guess{i}", headers=guesser).status_code for i in range(8)]
    assert codes[:5] == [404] * 5 and codes[5:] == [429] * 3
    assert public.get(f"/s/{t}/status", headers=guesser).status_code == 429
    assert public.get(f"/s/{t}/status", headers={"X-Forwarded-For": "198.51.100.4"}).status_code == 200


# --- the app's own routes ----------------------------------------------------------------------------

def test_app_creates_shows_and_stops_a_link(env):
    app, _, c, public = env
    assert c.get("/api/share").json() == {"share": None, "max_viewers": 5}
    r = c.post("/api/share", json={"duration": "1h"})
    assert r.status_code == 200
    share = r.json()["share"]
    token = app.state.shares.current().token
    assert share["url"] == f"https://testserver:8443/s/{token}"
    assert share["duration"] == "1h" and share["viewers"] == 0 and share["expires_at"] > 0
    assert c.get("/api/share").json()["share"] == share
    assert c.delete("/api/share").json()["share"] is None
    assert public.get(f"/s/{token}/status").status_code == 410
    assert token not in str(c.get("/api/actions").json())


def test_share_url_can_be_set_in_the_config(tmp_path):
    app = create_app(Settings(token="t", data_dir=tmp_path, share_url="https://cam.example/"), link=FakeLink())
    with TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50000)) as c:
        auth.set_pin(app.state.db, PIN)
        c.post("/api/auth/login", json={"pin": PIN})
        url = c.post("/api/share", json={"duration": "1h"}).json()["share"]["url"]
    assert url.startswith("https://cam.example/s/")


def test_print_link_while_idle_is_refused(env):
    _, link, c, _ = env
    link.state = IDLE
    r = c.post("/api/share", json={"duration": "print"})
    assert r.status_code == 409 and "print" in r.json()["detail"]


def test_unknown_duration_is_refused(env):
    assert env[2].post("/api/share", json={"duration": "forever"}).status_code == 422


def test_only_the_app_may_share(env):
    app, _, c, _ = env
    mcp = TestClient(app, base_url="https://testserver", headers={"Authorization": f"Bearer {app.state.mcp_key}"})
    assert mcp.post("/api/share", json={"duration": "1h"}).status_code == 403
    c.cookies.clear()
    assert c.post("/api/share", json={"duration": "1h"}).status_code == 401
    assert c.get("/api/share").status_code == 401
    assert app.state.shares.current() is None


# --- running it ---------------------------------------------------------------------------------------

def free_port():
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_the_public_server_listens_on_its_own_loopback_port(tmp_path):
    port = free_port()
    app = create_app(Settings(token="t", data_dir=tmp_path, share_port=port), link=FakeLink(),
                     camera=FakeCamera(), serve_share=True)
    with TestClient(app):
        t = app.state.shares.create("1h").token
        assert httpx.get(f"http://127.0.0.1:{port}/s/{t}/status").status_code == 200
        assert httpx.get(f"http://127.0.0.1:{port}/api/status").status_code == 404
    with pytest.raises(httpx.TransportError):
        httpx.get(f"http://127.0.0.1:{port}/s/{t}/status", timeout=1)


def test_a_taken_port_does_not_stop_printhub(tmp_path):
    import socket

    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        app = create_app(Settings(token="t", data_dir=tmp_path, share_port=other.getsockname()[1]),
                         link=FakeLink(), camera=FakeCamera(), serve_share=True)
        with TestClient(app) as c:
            assert c.get("/api/status").status_code == 401
