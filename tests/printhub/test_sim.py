"""End-to-end link behaviour against the simulated printer (tests/sim_printer.py), no printer needed."""

import asyncio

import pytest

from printhub.cc2.link import PrinterError, PrinterLink, PrinterTimeout
from printhub.config import Settings
from sim_printer import FakeClock, SN, SimPrinter, settle


async def inline(fn, *a):
    return fn(*a)


def run(body, **sim_kw):
    async def main():
        clock = FakeClock()
        sim = SimPrinter(clock)
        link = PrinterLink(Settings(token="tok"), transport_factory=sim.factory, clock=clock, sn=SN,
                           jitter=False, blocking=inline, client_id="ph_sim")
        try:
            await body(sim, clock, link)
        finally:
            await link.stop()
    asyncio.run(main())


async def up(sim, clock, link):
    await link.start()
    await clock.advance(1)
    assert link.state.online


def test_registration_then_seed_from_fixture_replies():
    async def body(sim, clock, link):
        await up(sim, clock, link)
        assert sim.registers == [{"client_id": "ph_sim", "request_id": "ph_sim_req"}]
        assert [r["method"] for r in sim.requests[:2]] == [1002, 2005]
        assert len(link.state.canvas) == 4 and link.state.state == "idle"
    run(body)


def test_fixture_push_replay_drives_state_to_printing():
    async def body(sim, clock, link):
        await up(sim, clock, link)
        seen = set()
        for _ in range(len(sim.pushes)):
            sim.push_status(1)
            await settle()
            seen.add(link.state.state)
        assert {"printing", "paused"} <= seen
    run(body)


def test_too_many_clients_backs_off_1_2_4_then_recovers():
    async def body(sim, clock, link):
        sim.faults.register_reply = "too many clients"
        await link.start()
        await clock.advance(0.5)
        assert len(sim.transports) == 1 and not link.state.online
        await clock.advance(1.0)      # first backoff 1 s
        assert len(sim.transports) == 2
        await clock.advance(2.0)      # then 2 s
        assert len(sim.transports) == 3
        await clock.advance(3.0)      # then 4 s (due at t=7): not yet
        assert len(sim.transports) == 3
        sim.faults.register_reply = "ok"
        await clock.advance(1.0)
        assert len(sim.transports) == 4 and link.state.online
        assert {r["client_id"] for r in sim.registers} == {"ph_sim"}   # same id on every attempt
    run(body)


def test_dropped_connection_reconnects_and_reseeds():
    async def body(sim, clock, link):
        await up(sim, clock, link)
        sim.t.drop_connection()
        await settle()
        assert not link.state.online
        await clock.advance(1.5)
        assert len(sim.transports) == 2 and link.state.online
    run(body)


def test_dropped_request_times_out_and_link_stays_up():
    async def body(sim, clock, link):
        await up(sim, clock, link)
        sim.faults.drop.add(1044)
        task = asyncio.ensure_future(link.request(1044, {}))
        await clock.advance(10.5)
        with pytest.raises(PrinterTimeout):
            await task
        assert link.state.online
        sim.faults.drop.clear()
        assert (await link.request(1044, {}))["file_list"]
    run(body)


def test_pause_reply_delay_resolves_late_but_within_timeout():
    async def body(sim, clock, link):
        await up(sim, clock, link)
        sim.faults.delay[1021] = 6.0
        task = asyncio.ensure_future(link.request(1021, {}))
        await clock.advance(5.9)
        assert not task.done()
        await clock.advance(0.2)
        assert (await task)["error_code"] == 0
    run(body)


def test_pause_reply_later_than_timeout_raises_timeout_not_error():
    async def body(sim, clock, link):
        await up(sim, clock, link)
        sim.faults.delay[1022] = 500.0
        task = asyncio.ensure_future(link.request(1022, {}))
        await clock.advance(120)
        with pytest.raises(PrinterTimeout):
            await task
        await clock.advance(400)       # the late reply then arrives for a request nobody waits for
        assert link.state.online
    run(body)


def test_printer_error_code_raises():
    async def body(sim, clock, link):
        await up(sim, clock, link)
        sim.faults.replies[1023] = {"error_code": 1009}
        with pytest.raises(PrinterError):
            await link.request(1023, {})
    run(body)


def test_large_1036_reply_is_read_whole():
    async def body(sim, clock, link):
        await up(sim, clock, link)
        sim.big_1036(50)
        import json
        assert len(json.dumps(sim.faults.replies[1036])) > 19_000
        r = await link.request(1036, {})
        assert len(r["history_task_list"]) == 50 and r["total"] == 50
    run(body)


def test_silent_printer_goes_offline_after_pong_timeout():
    async def body(sim, clock, link):
        await up(sim, clock, link)
        sim.faults.pong = False
        await clock.advance(80)
        assert not link.state.online or len(sim.transports) > 1
    run(body)
