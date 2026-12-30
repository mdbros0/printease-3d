"""A simulated CC2 for tests: FakeTransport implements link.Transport and answers from the saved
fixtures in tests/fixtures/cc2, so a protocol feature can be tested end to end without the printer.

    sim = SimPrinter(clock)                # clock: FakeClock below (virtual time)
    link = PrinterLink(settings, transport_factory=sim.factory, clock=clock, sn=SN, ...)
    sim.push_status(3)                     # replay the next 3 api_status pushes from a fixture
    sim.faults.drop.add(1036)              # never answer 1036
    sim.faults.delay[1020] = 8.0           # answer 1020 after 8 virtual seconds (late reply)
    sim.faults.register_reply = "too many clients"
    sim.big_1036(50)                       # ~20 KB history reply (50 jobs)

Fixture replies are captured traffic (serial number redacted). Methods the fixtures lack
(1051, 1038, ...) get a plain {"error_code": 0} ack.
"""

from __future__ import annotations

import asyncio
import copy
import heapq
import itertools
import json
from dataclasses import dataclass, field
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures" / "cc2"
SN = "SN1"
ALL_METHODS = (1002, 2005, 1020, 1021, 1022, 1023, 1036, 1044, 1051)


class FakeClock:
    """Virtual time for PrinterLink: sleeps resolve only when the test advances the clock."""

    def __init__(self) -> None:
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


def load_fixture(name: str) -> list[dict]:
    return [json.loads(x) for x in (FIXTURES / name).read_text(encoding="utf-8").splitlines() if x.strip()]


def fixture_replies() -> dict[int, dict]:
    """First captured api_response result for each method, across all fixtures."""
    out: dict[int, dict] = {}
    for f in sorted(FIXTURES.glob("*.jsonl")):
        for r in load_fixture(f.name):
            p = r["payload"]
            if r["dir"] == "in" and r["topic"].endswith("/api_response") and isinstance(p.get("result"), dict):
                m = p.get("method")
                if m != 6000 and m is not None:
                    out.setdefault(m, p["result"])
    return out


def fixture_pushes(name: str = "print-start-pause-resume-stop.jsonl") -> list[dict]:
    return [r["payload"] for r in load_fixture(name)
            if r["dir"] == "in" and r["topic"].endswith("/api_status") and r["payload"].get("method") == 6000]


def big_history(jobs: int = 50) -> dict:
    """A 1036 reply with `jobs` entries (about 400 bytes each: 50 jobs is ~20 KB)."""
    return {"error_code": 0, "total": jobs, "history_task_list": [
        {"task_id": f"{i:036d}", "task_name": f"part-{i}-with-a-long-descriptive-name.gcode",
         "begin_time": 1_765_000_000 + i * 3600, "end_time": 1_765_000_000 + i * 3600 + 1800,
         "task_status": 1, "time_lapse_video_status": 2,
         "time_lapse_video_url": f"video/part-{i}-with-a-long-descriptive-name{1765000000 + i}.mp4",
         "time_lapse_video_size": 12_345_678, "time_lapse_video_duration": 42,
         "thumbnail": "x" * 120} for i in range(jobs)]}


@dataclass
class Faults:
    register_reply: str | None = "ok"     # None: never answer; "too many clients": refuse
    drop: set = field(default_factory=set)        # methods that never get a reply
    delay: dict = field(default_factory=dict)     # method -> virtual seconds until the reply
    pong: bool = True
    replies: dict = field(default_factory=dict)   # method -> result override (dict or callable(params))


class SimPrinter:
    """The printer side of one broker: registrations, replies, pushes and a log of what we sent."""

    def __init__(self, clock: FakeClock | None = None, sn: str = SN) -> None:
        self.clock, self.sn = clock, sn
        self.faults = Faults()
        self.replies = fixture_replies()
        self.pushes = fixture_pushes()
        self._push_at = 0
        self.transports: list[SimTransport] = []
        self.published: list[tuple[str, dict]] = []   # everything the client sent, in order
        self.registers: list[dict] = []
        self.pings = 0
        self.echo = True   # the real broker echoes our own publishes back to us on wildcard topics

    def factory(self) -> "SimTransport":
        t = SimTransport(self)
        self.transports.append(t)
        return t

    @property
    def t(self) -> "SimTransport":
        return self.transports[-1]

    @property
    def requests(self) -> list[dict]:
        """Every api_request with a method (no PINGs), in the order sent."""
        return [o for tp, o in self.published if tp.endswith("/api_request") and "method" in o]

    def big_1036(self, jobs: int = 50) -> None:
        self.faults.replies[1036] = big_history(jobs)

    def push_status(self, n: int = 1) -> None:
        """Deliver the next n fixture api_status pushes (a replay of a real print)."""
        for p in self.pushes[self._push_at:self._push_at + n]:
            self.t.deliver(f"elegoo/{self.sn}/api_status", copy.deepcopy(p))
        self._push_at += n

    def push(self, result: dict) -> None:
        self.t.deliver(f"elegoo/{self.sn}/api_status", {"id": 0, "method": 6000, "result": result})

    def result_for(self, method: int, params: dict) -> dict:
        r = self.faults.replies.get(method, self.replies.get(method, {"error_code": 0}))
        r = r(params) if callable(r) else copy.deepcopy(r)
        r.setdefault("error_code", 0)
        return r


class SimTransport:
    """link.Transport for one connection. Callbacks run synchronously inside publish()."""

    def __init__(self, printer: SimPrinter) -> None:
        self.p = printer
        self.on_message = None
        self.on_disconnect = None
        self.client_id: str | None = None
        self.subs: list[str] = []
        self.connected = False

    def connect(self, host, port, username, password, client_id):
        self.client_id, self.connected = client_id, True

    def subscribe(self, topic):
        self.subs.append(topic)

    def disconnect(self):
        self.connected = False

    def deliver(self, topic, obj):
        if self.on_message:
            self.on_message(topic, obj)

    def drop_connection(self):
        """The network dies: the client's on_disconnect fires."""
        self.connected = False
        if self.on_disconnect:
            self.on_disconnect()

    def publish(self, topic, obj):
        p, base = self.p, f"elegoo/{self.p.sn}"
        p.published.append((topic, obj))
        if p.echo:
            self.deliver(topic, obj)  # our own message coming back, as on the real broker
        if topic == f"{base}/api_register":
            p.registers.append(obj)
            if p.faults.register_reply is not None:
                self.deliver(f"{base}/{obj['request_id']}/register_response",
                             {"client_id": obj["client_id"], "error": p.faults.register_reply})
        elif topic == f"{base}/{self.client_id}/api_request":
            resp = f"{base}/{self.client_id}/api_response"
            if obj.get("type") == "PING":
                p.pings += 1
                if p.faults.pong:
                    self.deliver(resp, {"type": "PONG"})
                return
            m = obj["method"]
            if m in p.faults.drop:
                return
            reply = {"id": obj["id"], "method": m, "result": p.result_for(m, obj.get("params") or {})}
            delay = p.faults.delay.get(m)
            if delay:
                asyncio.get_running_loop().create_task(self._later(delay, resp, reply))
            else:
                self.deliver(resp, reply)

    async def _later(self, delay: float, topic: str, obj: dict) -> None:
        await self.p.clock.sleep(delay)
        if self.connected:
            self.deliver(topic, obj)
