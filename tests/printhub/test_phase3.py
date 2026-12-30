"""Phase 3 optimizations: echo filtering, no polling, freshness gate, single-flight history,
stable error codes, gzip static files."""

import asyncio
import gzip
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from printhub.cc2.link import PrinterLink
from printhub.config import Settings
from printhub.db import open_db
from printhub.safety import Gate, SafetyError
from sim_printer import FakeClock, SN, SimPrinter, settle

from fakes import FakeLink, IDLE, PRINTING


async def inline(fn, *a):
    return fn(*a)


def run(body):
    async def main():
        clock = FakeClock()
        sim = SimPrinter(clock)
        link = PrinterLink(Settings(token="tok"), transport_factory=sim.factory, clock=clock, sn=SN,
                           jitter=False, blocking=inline, client_id="ph_sim")
        try:
            await link.start()
            await clock.advance(1)
            await body(sim, clock, link)
        finally:
            await link.stop()
    asyncio.run(main())


# --- link ------------------------------------------------------------------------------------

def test_own_echoed_requests_are_dropped_before_parsing():
    async def body(sim, clock, link):
        seen = []
        orig = link._dispatch
        link._dispatch = lambda topic, obj: (seen.append(topic), orig(topic, obj))[1]
        sim.echo = True  # the broker bounces our api_request / api_register publishes back
        await link.request(1044, {})
        sim.t.deliver(f"elegoo/{SN}/api_register", {"client_id": "x", "request_id": "x_req"})
        await settle()
        assert seen and all(not t.endswith(("/api_request", "/api_register")) for t in seen)
        assert any(t.endswith("/api_response") for t in seen)  # real replies still get through
    run(body)


def test_no_periodic_polling_requests():
    async def body(sim, clock, link):
        n = len(sim.requests)
        assert [r["method"] for r in sim.requests] == [1002, 2005]  # the seed, nothing else
        await clock.advance(600)  # ten idle minutes
        assert len(sim.requests) == n, "PrintEase 3D must not poll the printer; pushes carry the state"
        assert sim.pings >= 50  # only the 10 s PING heartbeat
    run(body)


def test_heard_age_counts_pongs_and_pushes():
    async def body(sim, clock, link):
        assert link.heard_age() <= 1.0
        await clock.advance(9)
        assert link.heard_age() < 10.5  # PONG came after the PING at 10 s
        sim.faults.pong = False
        await clock.advance(30)
        assert link.heard_age() > 15
        sim.push({"extruder": {"temperature": 30}})
        await settle()
        assert link.heard_age() < 1
    run(body)


# --- freshness gate ---------------------------------------------------------------------------

class AgedLink(FakeLink):
    heard = 0.0

    def heard_age(self):
        return self.heard


def gate(tmp_path, link):
    return Gate(link, open_db(tmp_path / "db"), Settings(token="t"))


def test_gate_refuses_stale_telemetry_without_sending(tmp_path):
    link = AgedLink(PRINTING)
    link.heard = 16.0
    with pytest.raises(SafetyError) as e:
        asyncio.run(gate(tmp_path, link).run("pause", {}, "app"))
    assert e.value.code == "telemetry_stale" and link.sent == []


def test_gate_allows_fresh_telemetry(tmp_path):
    link = AgedLink(PRINTING)
    link.heard = 14.0
    asyncio.run(gate(tmp_path, link).run("pause", {}, "app"))
    assert link.sent


# --- API: stable error codes, single-flight history ---------------------------------------------

from test_api_slices import env  # noqa: E402,F401  (fixture)


def test_control_errors_carry_a_stable_code(env):
    app, c, tmp = env
    app.state.link.state = IDLE
    r = c.post("/api/control/pause")
    assert r.status_code == 409 and r.json()["code"] == "refused" and "nothing to pause" in r.json()["detail"]
    app.state.link.state = replace(IDLE, online=False)
    r = c.post("/api/control/pause")
    assert r.status_code == 503 and r.json()["code"] == "printer_offline"


def test_api_stale_telemetry_is_409_with_code(env):
    app, c, tmp = env
    app.state.link.state = PRINTING
    app.state.link.heard_age = lambda: 20.0
    r = c.post("/api/control/pause")
    assert r.status_code == 409 and r.json()["code"] == "telemetry_stale"
    assert app.state.link.sent == []


def test_plain_http_errors_get_a_default_code(env):
    app, c, tmp = env
    r = c.get("/api/library/models/999999")
    assert r.status_code == 404 and r.json()["code"] == "not_found"


def test_concurrent_history_requests_send_one_1036_and_reuse_the_reply(env):
    app, c, tmp = env
    link = app.state.link
    link.replies[1036] = {"history_task_list": []}
    from test_api_history import feed
    feed(app, c, replace(PRINTING, filename="old.gcode"), IDLE)  # one history row, so the page asks for timelapses
    import concurrent.futures as cf
    with cf.ThreadPoolExecutor(4) as ex:
        list(ex.map(lambda _: c.get("/api/history"), range(4)))
    assert [m for m, _ in link.sent].count(1036) == 1
    c.get("/api/history")
    assert [m for m, _ in link.sent].count(1036) == 1      # cached
    c.get("/api/history?refresh=1")
    assert [m for m, _ in link.sent].count(1036) == 2      # the button forces a fresh read


# --- gzip static -------------------------------------------------------------------------------

def test_static_files_are_gzipped_and_still_correct(tmp_path):
    from printhub.app import create_app
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    body = "console.log('hello');" * 500
    (static / "assets" / "app.js").write_text(body)
    (static / "sw.js").write_text("self.skipWaiting();" * 100)
    (static / "icon.png").write_bytes(b"\x89PNG" + bytes(2000))
    (static / "index.html").write_text("<html>" + "x" * 3000 + "</html>")
    app = create_app(Settings(token="t", data_dir=tmp_path / "d"), link=FakeLink(), static_dir=static)
    with TestClient(app) as c:
        r = c.get("/assets/app.js", headers={"accept-encoding": "gzip"})
        assert r.headers["content-encoding"] == "gzip" and r.text == body and "javascript" in r.headers["content-type"]
        assert int(r.headers["content-length"]) < len(body) / 5
        assert c.get("/sw.js", headers={"accept-encoding": "gzip"}).headers["content-encoding"] == "gzip"
        assert c.get("/", headers={"accept-encoding": "gzip"}).headers["content-encoding"] == "gzip"
        assert "content-encoding" not in c.get("/assets/app.js", headers={"accept-encoding": "identity"}).headers
        assert "content-encoding" not in c.get("/icon.png", headers={"accept-encoding": "gzip"}).headers
        assert c.get("/assets/nope.js", headers={"accept-encoding": "gzip"}).status_code == 404
