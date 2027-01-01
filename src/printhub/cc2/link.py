"""PrinterLink: the ONE MQTT session to the CC2 (spec §5). Registers, seeds state from 1002 + 2005,
merges 6000 deltas, PINGs every 10 s, reconnects with capped backoff, correlates requests.

Phase 0 facts used here (docs/cc2-protocol.md): registrations outlive the TCP connection for
1-3 min, so the client id is kept across reconnects ("already registered" is fine); pushes come
on elegoo/<sn>/api_status; other clients' traffic is visible on wildcard topics and is ignored;
motion commands answer only when the motion is done.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import secrets
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterator, Protocol

from .methods import TIMEOUTS
from .state import LastCanvas, PrinterState, StatusTracker, api_error_name
from ..config import Settings

log = logging.getLogger("printhub.link")

PING_INTERVAL = 10.0
PONG_TIMEOUT = 65.0
REGISTER_TIMEOUT = 3.0
DEFAULT_TIMEOUT = 10.0
GOOD_SESSION_S = 30.0  # a session must stay up this long before the backoff resets
REGISTERED = ("ok", "already registered")


class PrinterError(Exception):
    """A printer command failed: offline, refused, timed out or answered error_code != 0."""


class PrinterTimeout(PrinterError):
    """No reply in time. For motion commands the printer may still be doing it."""


class _SessionEnded(Exception):
    pass


class Transport(Protocol):
    on_message: Callable[[str, dict], None] | None
    on_disconnect: Callable[[], None] | None

    def connect(self, host: str, port: int, username: str, password: str, client_id: str) -> None: ...
    def subscribe(self, topic: str) -> None: ...
    def publish(self, topic: str, obj: dict) -> None: ...
    def disconnect(self) -> None: ...


class PahoTransport:
    """Transport over paho-mqtt; callbacks fire on paho's network thread."""

    def __init__(self) -> None:
        self.on_message: Callable[[str, dict], None] | None = None
        self.on_disconnect: Callable[[], None] | None = None
        self._c = None

    def connect(self, host, port, username, password, client_id) -> None:
        import paho.mqtt.client as mqtt

        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, protocol=mqtt.MQTTv311)
        c.username_pw_set(username, password)
        c.on_message = self._on_msg
        c.on_disconnect = lambda *a: self.on_disconnect and self.on_disconnect()
        c.connect(host, port, 60)  # blocking; PrinterLink runs it in a thread
        c.loop_start()
        self._c = c

    def _on_msg(self, client, userdata, msg) -> None:
        try:
            obj = json.loads(msg.payload)
        except ValueError:
            return
        if isinstance(obj, dict) and self.on_message:
            self.on_message(msg.topic, obj)

    def subscribe(self, topic: str) -> None:
        self._c.subscribe(topic, 1)

    def publish(self, topic: str, obj: dict) -> None:
        self._c.publish(topic, json.dumps(obj), 1)

    def disconnect(self) -> None:
        if self._c is not None:
            self._c.loop_stop()
            self._c.disconnect()
            self._c = None


def paho_transport() -> Transport:
    return PahoTransport()


class RealClock:
    monotonic = staticmethod(time.monotonic)
    sleep = staticmethod(asyncio.sleep)


def backoff_delays(base: float = 1.0, cap: float = 60.0, jitter: bool = True) -> Iterator[float]:
    d = base
    while True:
        yield random.uniform(d / 2, d) if jitter else d
        d = min(d * 2, cap)


def load_or_create_client_id(data_dir: Path) -> str:
    """A stable id, distinct from OctoEverywhere's/Orca's "1_PC_####": a restart re-registers the
    same id ("already registered") instead of holding one more of the printer's ~4 slots."""
    f = Path(data_dir) / "mqtt_client_id"
    if f.is_file() and f.read_text().strip():
        return f.read_text().strip()
    f.parent.mkdir(parents=True, exist_ok=True)
    cid = f"ph_{secrets.token_hex(4)}"
    f.write_text(cid + "\n")
    return cid


def _lookup_sn(settings: Settings) -> str:
    from .http import PrinterHttp  # http imports this module

    return PrinterHttp(settings.printer_host, settings.token, timeout=10).system_info()["system_info"]["sn"]


class PrinterLink:
    def __init__(self, settings: Settings, transport_factory: Callable[[], Transport] = paho_transport,
                 clock: Any = None, sn: str | None = None, jitter: bool = True,
                 blocking: Callable[..., Awaitable[Any]] | None = None,
                 client_id: str | None = None) -> None:
        self.settings = settings
        self._factory = transport_factory
        self._clock = clock or RealClock()
        self._sn = sn
        self._jitter = jitter
        self._blocking = blocking or asyncio.to_thread
        self.client_id = client_id or load_or_create_client_id(settings.data_dir)  # kept across reconnects
        self._tracker = StatusTracker()
        self._last_canvas = LastCanvas(settings.data_dir)  # an offline printer shows the slots as last read
        self._state = self._last_canvas.fill(PrinterState.offline())
        self._queues: list[asyncio.Queue] = []
        self._pending: dict[int, asyncio.Future] = {}
        self._next_id = 0
        self._gen = 0
        self._transport: Transport | None = None
        self._connected = False
        self._reg: asyncio.Future | None = None
        self._lost: asyncio.Event | None = None
        self._last_pong = 0.0
        self._delays: Iterator[float] | None = None
        self._up_since: float | None = None
        self._task: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._heard = 0.0  # when anything last arrived from the printer (push, reply or PONG)

    # --- public -----------------------------------------------------------------------------

    @property
    def state(self) -> PrinterState:
        return self._state

    @property
    def raw(self) -> dict:
        """The printer's full status as last merged: what `state` is read from."""
        return self._tracker.raw

    def heard_age(self) -> float:
        """Seconds since the last message from the printer. PONGs arrive every 10 s on a healthy link,
        so a quiet printer is still fresh; a dead link is not."""
        return self._clock.monotonic() - self._heard

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=256)
        q.put_nowait(self._state)
        self._queues.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._queues:
            self._queues.remove(q)

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._task = asyncio.create_task(self._run(), name="printer-link")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
        self._close("stopped")

    async def request(self, method: int, params: dict, timeout: float | None = None) -> dict:
        if not self._connected or self._transport is None:
            raise PrinterError("printer offline")
        timeout = timeout if timeout is not None else TIMEOUTS.get(method, DEFAULT_TIMEOUT)
        self._next_id += 1
        rid = self._next_id
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            self._transport.publish(self._topic("api_request"), {"id": rid, "method": method, "params": params})
            reply = await self._wait(fut, timeout)
        except asyncio.TimeoutError:
            raise PrinterTimeout(f"no answer to method {method} within {timeout:g} s") from None
        finally:
            self._pending.pop(rid, None)
        result = reply.get("result") or {}
        if result.get("error_code", 0) != 0:
            raise PrinterError(f"printer error {api_error_name(result.get('error_code'))} for method {method}")
        return result

    # --- session loop -------------------------------------------------------------------------

    async def _run(self) -> None:
        while True:
            try:
                await self._session()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - any failure ends the session, then back off
                log.warning("printer session ended: %s", e)
            self._close("connection lost")
            if self._up_since is not None and self._clock.monotonic() - self._up_since >= GOOD_SESSION_S:
                self._delays = None  # it stayed up: start the backoff over
            self._up_since = None
            if self._delays is None:
                self._delays = backoff_delays(jitter=self._jitter)
            await self._clock.sleep(next(self._delays))

    async def _session(self) -> None:
        if self._sn is None:
            self._sn = await self._blocking(_lookup_sn, self.settings)
        self._gen += 1
        gen, loop = self._gen, self._loop
        t = self._factory()
        self._transport = t
        t.on_message = lambda topic, obj, g=gen: loop.call_soon_threadsafe(self._handle, g, topic, obj)
        t.on_disconnect = lambda g=gen: loop.call_soon_threadsafe(self._on_lost, g)
        self._lost = asyncio.Event()
        await self._blocking(t.connect, self.settings.mqtt_host, self.settings.mqtt_port,
                             "elegoo", self.settings.token, self.client_id)
        rid = f"{self.client_id}_req"
        for topic in (f"elegoo/{self._sn}/{rid}/register_response", self._topic("api_response"),
                      f"elegoo/{self._sn}/api_status"):
            t.subscribe(topic)
        self._reg = loop.create_future()
        t.publish(f"elegoo/{self._sn}/api_register", {"client_id": self.client_id, "request_id": rid})
        try:
            reply = await self._wait(self._reg, REGISTER_TIMEOUT)
        except asyncio.TimeoutError:
            raise _SessionEnded("no register_response") from None
        if reply.get("error") not in REGISTERED:
            raise _SessionEnded(f"registration refused: {reply.get('error')}")
        self._connected = True
        self._last_pong = self._clock.monotonic()
        self._tracker = StatusTracker()
        self._tracker.full(await self.request(1002, {}))
        try:
            self._tracker.canvas(await self.request(2005, {}))
        except PrinterError as e:
            log.warning("CANVAS status unavailable: %s", e)
        self._publish_state()
        self._up_since = self._clock.monotonic()
        while True:
            if await self._lost_or_sleep(PING_INTERVAL):
                raise _SessionEnded("transport disconnected")
            if self._clock.monotonic() - self._last_pong > PONG_TIMEOUT:
                raise _SessionEnded(f"no PONG for {PONG_TIMEOUT:g} s")
            t.publish(self._topic("api_request"), {"type": "PING"})

    # --- helpers --------------------------------------------------------------------------------

    def _topic(self, leaf: str) -> str:
        return f"elegoo/{self._sn}/{self.client_id}/{leaf}"

    async def _wait(self, fut: asyncio.Future, timeout: float):
        sleeper = asyncio.ensure_future(self._clock.sleep(timeout))
        try:
            await asyncio.wait({fut, sleeper}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            sleeper.cancel()
        if fut.done():
            return fut.result()
        raise asyncio.TimeoutError

    async def _lost_or_sleep(self, seconds: float) -> bool:
        lost = asyncio.ensure_future(self._lost.wait())
        try:
            await self._wait(lost, seconds)
            return True
        except asyncio.TimeoutError:
            return False
        finally:
            lost.cancel()

    def _on_lost(self, gen: int) -> None:
        if gen == self._gen and self._lost is not None:
            self._connected = False
            self._lost.set()
            self._set_state(PrinterState.offline())

    def _close(self, why: str) -> None:
        self._connected = False
        t, self._transport = self._transport, None
        if t is not None:
            try:
                t.disconnect()
            except Exception:  # noqa: BLE001
                pass
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(PrinterError(f"printer {why}"))
        self._pending.clear()
        self._set_state(PrinterState.offline())

    def _handle(self, gen: int, topic: str, obj: dict) -> None:
        if gen != self._gen:
            return
        if topic.endswith(("/api_request", "/api_register")):
            return  # our own publishes (and other clients') bounced back: nothing to parse
        self._heard = self._clock.monotonic()
        try:
            self._dispatch(topic, obj)
        except Exception:  # noqa: BLE001 - one bad message must not stop the stream
            log.warning("ignored a message on %s that could not be handled", topic, exc_info=True)

    def _dispatch(self, topic: str, obj: dict) -> None:
        if topic.endswith("/register_response"):
            if self._reg is not None and not self._reg.done():
                self._reg.set_result(obj)
        elif self._sn and topic == self._topic("api_response"):
            if obj.get("type") == "PONG":
                self._last_pong = self._clock.monotonic()
            elif obj.get("method") == 6000:
                self._delta(obj)
            else:
                fut = self._pending.get(obj.get("id"))
                if fut is not None and not fut.done():
                    fut.set_result(obj)
        elif topic.endswith("/api_status") and obj.get("method") == 6000:
            self._delta(obj)

    def _delta(self, obj: dict) -> None:
        if not (isinstance(obj.get("result"), dict) and self._connected):
            return
        before = self._tracker.raw
        if self._tracker.delta(obj["result"]):
            try:
                self._publish_state()
            except Exception:
                self._tracker.raw = before  # keep the last state that parsed
                raise

    def _publish_state(self) -> None:
        self._set_state(self._tracker.state(datetime.now().astimezone()))

    def _set_state(self, s: PrinterState) -> None:
        s = self._last_canvas.fill(s)
        if s == self._state:
            return
        self._state = s
        for q in self._queues:
            if q.full():
                q.get_nowait()
            q.put_nowait(s)
