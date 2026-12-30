import asyncio
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from printhub.camera import LINGER_S, Camera, MjpegParser

FRAME = (Path(__file__).parents[1] / "fixtures" / "cc2" / "frame.jpg").read_bytes()


def part(jpeg=FRAME, length=True):
    head = b"--frame\r\nContent-Type: image/jpeg\r\n"
    if length:
        head += f"Content-Length: {len(jpeg)}\r\n".encode()
    return head + b"\r\n" + jpeg + b"\r\n"


class FakeCam(BaseHTTPRequestHandler):
    """The CC2's port-8080 MJPEG server. drop_after: close each connection after N frames."""

    connects = 0
    active = 0
    drop_after: int | None = None
    lock = threading.Lock()

    def do_GET(self):
        with FakeCam.lock:
            FakeCam.connects += 1
            FakeCam.active += 1
        try:
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Connection", "close")
            self.end_headers()
            n = 0
            while FakeCam.drop_after is None or n < FakeCam.drop_after:
                self.wfile.write(part())
                self.wfile.flush()
                n += 1
                time.sleep(0.02)
        except OSError:
            pass
        finally:
            with FakeCam.lock:
                FakeCam.active -= 1

    def log_message(self, *a):
        pass


@pytest.fixture
def cam_url():
    FakeCam.connects, FakeCam.active, FakeCam.drop_after = 0, 0, None
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeCam)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/?action=stream"
    srv.shutdown()


@pytest.fixture
def dead_url():
    """Accepts and hangs up at once (a refused localhost connect takes ~2 s on Windows)."""
    import socket

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(50)
    stop = threading.Event()

    def loop():
        srv.settimeout(0.1)
        while not stop.is_set():
            try:
                c, _ = srv.accept()
                c.close()
            except OSError:
                pass
    threading.Thread(target=loop, daemon=True).start()
    yield f"http://127.0.0.1:{srv.getsockname()[1]}/?action=stream"
    stop.set()
    srv.close()


def fast(url, **kw):
    return Camera(url, linger=kw.pop("linger", 0.3), delays=lambda: iter([0.05] * 1000), **kw)


async def take(gen, n):
    out = []
    async for f in gen:
        out.append(f)
        if len(out) == n:
            break
    return out


async def wait_for(cond, timeout=3.0):
    t0 = time.monotonic()
    while not cond():
        if time.monotonic() - t0 > timeout:
            raise AssertionError("condition not met")
        await asyncio.sleep(0.02)


# --- parser ----------------------------------------------------------------------------------------

def test_parser_handles_split_parts_and_missing_length():
    p = MjpegParser()
    data = part() + part(length=False) + part()
    frames = []
    for i in range(0, len(data), 777):  # arbitrary chunking
        frames += p.feed(data[i:i + 777])
    assert frames == [FRAME, FRAME, FRAME]


def test_linger_default_is_10s():
    assert LINGER_S == 10.0


# --- fan-out --------------------------------------------------------------------------------------

def test_two_viewers_share_one_upstream(cam_url):
    async def main():
        cam = fast(cam_url)
        await cam.start()
        a, b = cam.subscribe(), cam.subscribe()
        fa, fb = await asyncio.gather(take(a, 5), take(b, 5))
        assert fa[0] == FRAME and fb[0] == FRAME
        assert FakeCam.connects == 1
        assert cam.latest_jpeg() == FRAME
        await a.aclose()
        await b.aclose()
        await cam.stop()
    asyncio.run(main())


def test_no_upstream_until_someone_watches(cam_url):
    async def main():
        cam = fast(cam_url)
        await cam.start()
        await asyncio.sleep(0.3)
        assert FakeCam.connects == 0 and cam.latest_jpeg() is None
        await cam.stop()
    asyncio.run(main())


def test_upstream_closed_after_last_viewer_lingers(cam_url):
    async def main():
        cam = fast(cam_url, linger=0.5)
        await cam.start()
        g = cam.subscribe()
        await take(g, 3)
        await g.aclose()
        await asyncio.sleep(0.2)
        assert FakeCam.active == 1  # still lingering: a quick return reuses it
        await wait_for(lambda: FakeCam.active == 0, timeout=3)
        g2 = cam.subscribe()  # comes back: a new upstream
        await take(g2, 2)
        assert FakeCam.connects == 2
        await g2.aclose()
        await cam.stop()
    asyncio.run(main())


def test_viewers_get_frames_again_after_upstream_drop(cam_url):
    async def main():
        FakeCam.drop_after = 4
        cam = fast(cam_url)
        await cam.start()
        g = cam.subscribe()
        frames = await asyncio.wait_for(take(g, 15), 10)
        assert len(frames) == 15 and FakeCam.connects >= 3
        await g.aclose()
        await cam.stop()
    asyncio.run(main())


def test_unreachable_camera_keeps_retrying(dead_url):
    async def main():
        cam = Camera(dead_url, linger=0.3,
                     delays=lambda: iter([0.05] * 1000))
        await cam.start()
        g = cam.subscribe()
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(take(g, 1), 0.5)
        assert cam.errors >= 2
        await cam.stop()
    asyncio.run(main())


# --- snapshot and keepalive ------------------------------------------------------------------------

def test_snapshot_opens_upstream_briefly(cam_url):
    async def main():
        cam = fast(cam_url, linger=0.3)
        await cam.start()
        assert await cam.snapshot(timeout=3) == FRAME
        await wait_for(lambda: FakeCam.active == 0)
        await cam.stop()
    asyncio.run(main())


def test_snapshot_times_out_when_camera_down(dead_url):
    async def main():
        cam = Camera(dead_url, linger=0.3, delays=lambda: iter([0.05] * 1000))
        await cam.start()
        assert await cam.snapshot(timeout=0.4) is None
        await cam.stop()
    asyncio.run(main())


def test_keepalive_while_active_only(cam_url):
    calls = []

    async def keepalive():
        calls.append(time.monotonic())

    async def main():
        cam = fast(cam_url, linger=0.2, keepalive=keepalive, keepalive_s=0.2)
        await cam.start()
        await asyncio.sleep(0.3)
        assert calls == []  # nobody watching: no 1042
        g = cam.subscribe()
        await take(g, 1)
        await asyncio.sleep(0.5)
        assert len(calls) >= 2
        await g.aclose()
        await wait_for(lambda: FakeCam.active == 0)
        n = len(calls)
        await asyncio.sleep(0.5)
        assert len(calls) == n
        await cam.stop()
    asyncio.run(main())


def test_keepalive_failure_does_not_stop_the_stream(cam_url):
    async def boom():
        raise RuntimeError("printer offline")

    async def main():
        cam = fast(cam_url, keepalive=boom, keepalive_s=0.05)
        await cam.start()
        g = cam.subscribe()
        assert len(await take(g, 10)) == 10
        await g.aclose()
        await cam.stop()
    asyncio.run(main())


def test_slow_viewer_does_not_hold_up_others(cam_url):
    async def main():
        cam = fast(cam_url)
        await cam.start()
        slow, quick = cam.subscribe(), cam.subscribe()
        await take(slow, 1)  # then never read again
        assert len(await asyncio.wait_for(take(quick, 20), 5)) == 20
        await slow.aclose()
        await quick.aclose()
        await cam.stop()
    asyncio.run(main())


# --- routes -----------------------------------------------------------------------------------------

class FakeCamera:
    def __init__(self, frames=3, snap=FRAME):
        self.frames, self.snap = frames, snap
        self.started = self.stopped = False

    async def start(self):
        self.started = True

    async def stop(self):
        self.stopped = True

    async def subscribe(self):
        for _ in range(self.frames):  # finite so TestClient can read the whole body
            yield FRAME

    async def snapshot(self, timeout=5.0):
        return self.snap


@pytest.fixture
def api(tmp_path):
    from fastapi.testclient import TestClient

    from fakes import FakeLink
    from printhub import auth
    from printhub.app import create_app
    from printhub.config import Settings

    cam = FakeCamera()
    app = create_app(Settings(token="t", data_dir=tmp_path), link=FakeLink(), camera=cam)
    with TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50000)) as c:
        auth.set_pin(app.state.db, "4826")
        c.post("/api/auth/login", json={"pin": "4826"})
        yield app, cam, c
    assert cam.started and cam.stopped


def test_stream_route_is_multipart_mjpeg(api):
    app, cam, c = api
    r = c.get("/api/camera/stream")
    assert r.status_code == 200
    assert r.headers["content-type"] == "multipart/x-mixed-replace; boundary=frame"
    assert MjpegParser().feed(r.content) == [FRAME] * 3
    assert "no-store" in r.headers["cache-control"]


def test_snapshot_route(api):
    app, cam, c = api
    r = c.get("/api/camera/snapshot.jpg")
    assert r.status_code == 200 and r.content == FRAME and r.headers["content-type"] == "image/jpeg"
    cam.snap = None
    assert c.get("/api/camera/snapshot.jpg").status_code == 503


def test_camera_routes_need_login(api):
    app, cam, c = api
    c.cookies.clear()
    assert c.get("/api/camera/stream").status_code == 401
    assert c.get("/api/camera/snapshot.jpg").status_code == 401


def test_default_camera_keepalive_sends_1042(tmp_path):
    from fakes import FakeLink
    from printhub.app import create_app
    from printhub.config import Settings

    link = FakeLink()
    app = create_app(Settings(token="t", data_dir=tmp_path, printer_host="10.9.9.9"), link=link)
    assert app.state.camera.url == "http://10.9.9.9:8080/?action=stream"
    asyncio.run(app.state.camera._keepalive())
    assert link.sent == [(1042, {"enable": True})]
