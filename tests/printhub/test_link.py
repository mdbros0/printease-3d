"""PrinterLink tests on virtual time with a fake MQTT transport that answers like the CC2."""

import asyncio
import heapq
import itertools

import pytest

from printhub.cc2.link import PrinterError, PrinterLink, backoff_delays
from printhub.config import Settings

SN = "SN1"
FULL = {"error_code": 0, "machine_status": {"status": 1, "sub_status": 0},
        "extruder": {"temperature": 21, "target": 0}, "heater_bed": {"temperature": 20, "target": 0},
        "led": {"status": 1}, "print_status": {"state": ""}}
CANVAS = {"error_code": 0, "canvas_info": {"active_canvas_id": 0, "active_tray_id": -1, "canvas_list": [
    {"canvas_id": 0, "connected": 1, "tray_list": [
        {"tray_id": i, "filament_type": "PLA", "filament_name": "PLA", "filament_color": c, "status": 1}
        for i, c in enumerate(["#FFFFFF", "#000000", "#F72221", "#898989"])]}]}}


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self._q: list = []
        self._n = itertools.count()

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, d: float) -> None:
        fut = asyncio.get_running_loop().create_future()
        heapq.heappush(self._q, (self.now + max(d, 0), next(self._n), fut))
        await fut

    async def advance(self, dt: float) -> None:
        end = self.now + dt
        await settle()
        while self._q and self._q[0][0] <= end:
            t, _, fut = heapq.heappop(self._q)
            self.now = max(self.now, t)
            if not fut.done():
                fut.set_result(None)
            await settle()
        self.now = end
        await settle()


async def settle(n: int = 20) -> None:
    for _ in range(n):
        await asyncio.sleep(0)


class FakeTransport:
    """Behaves like the printer's broker for one connection."""

    def __init__(self, world: "World"):
        self.world = world
        self.on_message = None
        self.on_disconnect = None
        self.client_id = None
        self.subs: list[str] = []
        self.connected = False

    def connect(self, host, port, username, password, client_id):
        assert (host, port, username, password) == ("192.168.1.50", 1883, "elegoo", "tok")
        self.client_id, self.connected = client_id, True

    def subscribe(self, topic):
        self.subs.append(topic)

    def disconnect(self):
        self.connected = False

    def deliver(self, topic, obj):
        self.on_message(topic, obj)

    def publish(self, topic, obj):
        w = self.world
        w.published.append((topic, obj))
        base = f"elegoo/{SN}"
        if topic == f"{base}/api_register":
            w.registers.append(obj)
            if w.register_reply is not None:
                self.deliver(f"{base}/{obj['request_id']}/register_response",
                             {"client_id": obj["client_id"], "error": w.register_reply})
        elif topic == f"{base}/{self.client_id}/api_request":
            resp = f"{base}/{self.client_id}/api_response"
            if obj.get("type") == "PING":
                w.pings += 1
                if w.pong:
                    self.deliver(resp, {"type": "PONG"})
                return
            m = obj["method"]
            if m in w.silent:
                return
            result = {1002: FULL, 2005: CANVAS}.get(m, w.replies.get(m, {"error_code": 0}))
            self.deliver(resp, {"id": obj["id"], "method": m, "result": result})


class World:
    def __init__(self):
        self.transports: list[FakeTransport] = []
        self.published: list = []
        self.registers: list = []
        self.register_reply: str | None = "ok"
        self.pong = True
        self.pings = 0
        self.silent: set[int] = set()
        self.replies: dict[int, dict] = {}

    def factory(self):
        t = FakeTransport(self)
        self.transports.append(t)
        return t

    @property
    def t(self) -> FakeTransport:
        return self.transports[-1]


SETTINGS = Settings(token="tok", printer_host="192.168.1.50")


async def inline(fn, *args):
    return fn(*args)


def run(coro_fn):
    """Run an async test body with a fresh world, clock and link."""
    async def main():
        w, clock = World(), FakeClock()
        link = PrinterLink(SETTINGS, transport_factory=w.factory, clock=clock, sn=SN, jitter=False,
                           blocking=inline, client_id="ph_test")
        try:
            await coro_fn(w, clock, link)
        finally:
            await link.stop()
    asyncio.run(main())


# --- connect, register, seed ----------------------------------------------------------------

def test_register_payload_and_seed_from_1002_and_2005():
    async def body(w, clock, link):
        await link.start()
        await clock.advance(1)
        cid = w.t.client_id
        assert w.registers == [{"client_id": cid, "request_id": f"{cid}_req"}]
        assert f"elegoo/{SN}/api_status" in w.t.subs
        assert f"elegoo/{SN}/{cid}/api_response" in w.t.subs
        methods = [o["method"] for _, o in w.published if "method" in o]
        assert methods[:2] == [1002, 2005]
        s = link.state
        assert s.online and s.state == "idle" and s.nozzle_c == 21
        assert [c.color for c in s.canvas] == ["#FFFFFF", "#000000", "#F72221", "#898989"]
    run(body)


def test_already_registered_counts_as_registered():
    async def body(w, clock, link):
        w.register_reply = "already registered"
        await link.start()
        await clock.advance(1)
        assert link.state.online
    run(body)


def test_deltas_update_state_and_reach_subscribers():
    async def body(w, clock, link):
        q = link.subscribe()
        await link.start()
        await clock.advance(1)
        w.t.deliver(f"elegoo/{SN}/api_status", {"id": 9, "method": 6000,
                                               "result": {"canvas_info": {"active_tray_id": 3}}})
        await settle()
        states = []
        while not q.empty():
            states.append(q.get_nowait())
        assert states[0].online is False  # current state on subscribe
        assert states[-1].active_tray == (0, 3)
        assert link.state.canvas[3].color == "#898989"  # canvas kept after the delta
    run(body)


# --- refusal, backoff, heartbeat ------------------------------------------------------------

def test_backoff_sequence_capped_at_60():
    assert list(itertools.islice(backoff_delays(jitter=False), 9)) == [1, 2, 4, 8, 16, 32, 60, 60, 60]


def test_backoff_jitter_stays_within_bounds():
    for d, base in zip(backoff_delays(jitter=True), [1, 2, 4, 8, 16, 32, 60, 60]):
        assert base * 0.5 <= d <= base


def test_too_many_clients_goes_offline_and_backs_off():
    async def body(w, clock, link):
        w.register_reply = "too many clients"
        await link.start()
        await clock.advance(0.5)
        assert link.state.online is False
        assert len(w.transports) == 1 and not w.t.connected  # disconnected after refusal
        # the refusal is immediate: retries at t=1 (+1), t=3 (+2), t=7 (+4)
        await clock.advance(1)
        assert len(w.transports) == 2
        await clock.advance(2)
        assert len(w.transports) == 3
        w.register_reply = "ok"
        await clock.advance(3)
        assert len(w.transports) == 3 and not link.state.online
        await clock.advance(1)
        assert len(w.transports) == 4 and link.state.online
    run(body)


def test_ping_every_10_seconds():
    async def body(w, clock, link):
        await link.start()
        await clock.advance(1)
        assert w.pings == 0
        await clock.advance(10)
        assert w.pings == 1
        await clock.advance(20)
        assert w.pings == 3
    run(body)


def test_no_pong_for_65s_reconnects_with_same_client_id():
    async def body(w, clock, link):
        await link.start()
        await clock.advance(1)
        first = w.t
        w.pong = False
        await clock.advance(60)
        assert len(w.transports) == 1 and link.state.online
        await clock.advance(10)  # >65 s since the last PONG
        assert not first.connected
        await clock.advance(5)
        assert len(w.transports) == 2 and link.state.online
        assert w.registers[0]["client_id"] == w.registers[1]["client_id"]  # no new slot burned
    run(body)


def test_transport_disconnect_marks_offline_and_reconnects():
    async def body(w, clock, link):
        await link.start()
        await clock.advance(1)
        w.t.on_disconnect()
        await settle()
        assert link.state.online is False
        await clock.advance(2)
        assert len(w.transports) == 2 and link.state.online
    run(body)


# --- requests ---------------------------------------------------------------------------------

def test_request_ids_increment_and_other_clients_replies_ignored():
    async def body(w, clock, link):
        await link.start()
        await clock.advance(1)
        w.silent.add(1029)
        task = asyncio.create_task(link.request(1029, {"power": 1}))
        await settle()
        sent = [o for _, o in w.published if o.get("method") == 1029][0]
        assert sent["id"] > max(o["id"] for _, o in w.published if o.get("method") in (1002, 2005))
        w.t.deliver(f"elegoo/{SN}/1_PC_OTHER/api_response",
                    {"id": sent["id"], "method": 1029, "result": {"error_code": 7}})
        await settle()
        assert not task.done()
        w.t.deliver(f"elegoo/{SN}/{w.t.client_id}/api_response",
                    {"id": sent["id"], "method": 1029, "result": {"error_code": 0}})
        assert (await task) == {"error_code": 0}
    run(body)


def test_request_error_code_raises():
    async def body(w, clock, link):
        await link.start()
        await clock.advance(1)
        w.replies[1045] = {"error_code": 1015}
        with pytest.raises(PrinterError, match="1015"):
            await link.request(1045, {})
    run(body)


def test_request_timeouts_10s_normal_90s_for_motion():
    async def body(w, clock, link):
        await link.start()
        await clock.advance(1)
        w.silent |= {1029, 1021}
        fast = asyncio.create_task(link.request(1029, {"power": 1}))
        slow = asyncio.create_task(link.request(1021, {}))
        await clock.advance(10.5)
        assert fast.done() and not slow.done()
        with pytest.raises(PrinterError, match="no answer"):
            fast.result()
        await clock.advance(79)  # t=90.5: deadline is t=91
        assert not slow.done()
        await clock.advance(1)
        assert slow.done()
        with pytest.raises(PrinterError, match="no answer"):
            slow.result()
    run(body)


def test_request_while_offline_raises():
    async def body(w, clock, link):
        with pytest.raises(PrinterError, match="offline"):
            await link.request(1002, {})
    run(body)


def test_stop_disconnects():
    async def body(w, clock, link):
        await link.start()
        await clock.advance(1)
        await link.stop()
        assert not w.t.connected
        assert link.state.online is False
    run(body)


def test_no_register_reply_times_out_after_3s():
    async def body(w, clock, link):
        w.register_reply = None
        await link.start()
        await clock.advance(2.9)
        assert len(w.transports) == 1 and w.t.connected
        await clock.advance(0.2)
        assert not w.t.connected
        await clock.advance(1)
        assert len(w.transports) == 2
    run(body)


def test_paho_transport_decodes_json_and_skips_garbage():
    from printhub.cc2.link import PahoTransport

    got = []
    t = PahoTransport()
    t.on_message = lambda topic, obj: got.append((topic, obj))

    class Msg:
        def __init__(self, topic, payload):
            self.topic, self.payload = topic, payload

    t._on_msg(None, None, Msg("a/b", b'{"x": 1}'))
    t._on_msg(None, None, Msg("a/b", b"not json"))
    t._on_msg(None, None, Msg("a/b", b"[1, 2]"))
    assert got == [("a/b", {"x": 1})]


def test_good_session_resets_backoff():
    async def body(w, clock, link):
        w.register_reply = "too many clients"
        await link.start()
        await clock.advance(3.5)  # tries at t=0, 1, 3; next backoff would be 4 s
        assert len(w.transports) == 3
        w.register_reply = "ok"
        await clock.advance(4)  # t=7.5: try 4 succeeds
        assert link.state.online and len(w.transports) == 4
        await clock.advance(30)  # stays up 30 s -> counts as a good session
        w.t.on_disconnect()
        await clock.advance(1.1)  # reset: retry after 1 s, not 8 s
        assert len(w.transports) == 5 and link.state.online
    run(body)


def test_session_that_drops_quickly_keeps_backing_off():
    async def body(w, clock, link):
        w.register_reply = "too many clients"
        await link.start()
        await clock.advance(3.5)  # tries at 0, 1, 3
        w.register_reply = "ok"
        await clock.advance(4)  # t=7.5: try 4 succeeds
        assert link.state.online and len(w.transports) == 4
        w.t.on_disconnect()  # drops after <1 s: printer crash loop
        await clock.advance(7.4)
        assert len(w.transports) == 4  # no 1 s hammering
        await clock.advance(1)  # next delay in the sequence is 8 s
        assert len(w.transports) == 5
    run(body)


def test_load_unload_allow_120s_and_timeout_is_distinct():
    from printhub.cc2.link import PrinterTimeout

    async def body(w, clock, link):
        await link.start()
        await clock.advance(1)
        w.silent |= {2001}
        task = asyncio.create_task(link.request(2001, {"canvas_id": 0, "tray_id": 3}))
        await clock.advance(100)
        assert not task.done()
        await clock.advance(21)
        with pytest.raises(PrinterTimeout):
            task.result()
    run(body)


def test_bad_push_keeps_last_good_state_and_recovers(monkeypatch):
    import printhub.cc2.state as st

    real = st.parse_status

    def flaky(raw, now):
        if raw.get("extruder", {}).get("temperature") == 666:
            raise TypeError("boom")
        return real(raw, now)

    monkeypatch.setattr(st, "parse_status", flaky)

    async def body(w, clock, link):
        await link.start()
        await clock.advance(1)
        push = lambda t: w.t.deliver(f"elegoo/{SN}/api_status",
                                     {"id": 1, "method": 6000, "result": {"extruder": {"temperature": t}}})
        push(99); await settle()
        assert link.state.nozzle_c == 99
        push(666); await settle()  # unparseable: ignored, last good state kept, still online
        assert link.state.online and link.state.nozzle_c == 99
        push(150); await settle()  # and later pushes still apply
        assert link.state.nozzle_c == 150
    run(body)


def test_default_client_id_distinct_from_octoeverywhere_and_persisted(tmp_path):
    from printhub.cc2.link import load_or_create_client_id

    a = load_or_create_client_id(tmp_path)
    assert a.startswith("ph_") and not a.startswith("1_PC_")
    assert load_or_create_client_id(tmp_path) == a
    link = PrinterLink(Settings(token="t", data_dir=tmp_path), sn=SN)
    assert link.client_id == a
