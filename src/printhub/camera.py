"""One upstream MJPEG connection to the CC2 camera, shared by every viewer.

The upstream opens only while someone watches (or a snapshot is wanted) and stays open for
LINGER_S after the last viewer leaves, so a quick return reuses it. Drops reconnect with
backoff. While it is open, `keepalive` (PrinterLink 1042 {"enable": true}) runs every
KEEPALIVE_S, as OctoEverywhere does. Phase 0: 640x360, ~20 fps, ~27 KB/frame, no auth.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator

import httpx

from .cc2.link import backoff_delays

log = logging.getLogger(__name__)

LINGER_S = 10.0
KEEPALIVE_S = 30.0
SNAPSHOT_MAX_AGE_S = 2.0
_SOI, _EOI = b"\xff\xd8", b"\xff\xd9"
_LEN = re.compile(rb"Content-Length:\s*(\d+)", re.I)
_MAX_BUF = 4 * 1024 * 1024


class MjpegParser:
    """multipart/x-mixed-replace → JPEG frames. Uses each part's Content-Length when given,
    else scans for the JPEG end marker."""

    def __init__(self) -> None:
        self.buf = b""

    def feed(self, data: bytes) -> list[bytes]:
        self.buf += data
        out = []
        while True:
            s = self.buf.find(_SOI)
            if s < 0:
                if len(self.buf) > 65536:
                    self.buf = self.buf[-1:]
                break
            m = None
            for m in _LEN.finditer(self.buf, 0, s):
                pass
            if m:
                end = s + int(m.group(1))
                if len(self.buf) < end:
                    break
            else:
                e = self.buf.find(_EOI, s + 2)
                if e < 0:
                    break
                end = e + 2
            out.append(self.buf[s:end])
            self.buf = self.buf[end:]
        if len(self.buf) > _MAX_BUF:
            self.buf = b""
        return out


class Camera:
    def __init__(self, url: str, *, linger: float = LINGER_S,
                 delays: Callable[[], Iterator[float]] = backoff_delays,
                 keepalive: Callable[[], Awaitable[object]] | None = None,
                 keepalive_s: float = KEEPALIVE_S, connect_timeout: float = 5.0) -> None:
        self.url, self.linger = url, linger
        self._delays, self._keepalive, self._keepalive_s = delays, keepalive, keepalive_s
        self._connect_timeout = connect_timeout
        self._viewers: set[asyncio.Queue] = set()
        self._snaps: list[asyncio.Future] = []
        self._latest: bytes | None = None
        self._latest_at = 0.0
        self._wake: asyncio.Event | None = None
        self._task: asyncio.Task | None = None
        self.errors = 0

    # --- public -----------------------------------------------------------------------------

    async def start(self) -> None:
        self._wake = asyncio.Event()
        self._task = asyncio.create_task(self._supervise(), name="camera")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None

    def latest_jpeg(self) -> bytes | None:
        return self._latest

    async def subscribe(self) -> AsyncIterator[bytes]:
        q: asyncio.Queue = asyncio.Queue(maxsize=2)  # a slow viewer drops frames, never blocks others
        self._viewers.add(q)
        self._poke()
        try:
            while True:
                yield await q.get()
        finally:
            self._viewers.discard(q)

    async def snapshot(self, timeout: float = 5.0) -> bytes | None:
        if self._latest and time.monotonic() - self._latest_at < SNAPSHOT_MAX_AGE_S:
            return self._latest
        fut = asyncio.get_running_loop().create_future()
        self._snaps.append(fut)
        self._poke()
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            return None
        finally:
            if fut in self._snaps:
                self._snaps.remove(fut)

    # --- internals ---------------------------------------------------------------------------

    def _poke(self) -> None:
        if self._wake:
            self._wake.set()

    def _wanted(self) -> bool:
        return bool(self._viewers or self._snaps)

    async def _supervise(self) -> None:
        assert self._wake is not None
        while True:
            await self._wake.wait()
            self._wake.clear()
            if not self._wanted():
                continue
            tasks = [asyncio.create_task(self._read_loop())]
            if self._keepalive:
                tasks.append(asyncio.create_task(self._keepalive_loop()))
            try:
                idle_since: float | None = None
                while True:
                    await asyncio.sleep(min(0.1, self.linger / 4))
                    if self._wanted():
                        idle_since = None
                    elif idle_since is None:
                        idle_since = time.monotonic()
                    elif time.monotonic() - idle_since >= self.linger:
                        break
            finally:
                for t in tasks:
                    t.cancel()
                for t in tasks:
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await t

    async def _read_loop(self) -> None:
        delays: Iterator[float] | None = None
        timeout = httpx.Timeout(self._connect_timeout, read=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            while True:
                try:
                    async with client.stream("GET", self.url) as r:
                        if r.status_code != 200:
                            raise ConnectionError(f"camera answered HTTP {r.status_code}")
                        parser = MjpegParser()
                        async for chunk in r.aiter_raw():
                            for frame in parser.feed(chunk):
                                delays = None
                                self._publish(frame)
                    raise ConnectionError("camera stream ended")
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # noqa: BLE001 - any upstream failure: back off and retry
                    self.errors += 1
                    log.debug("camera upstream: %s", e)
                if delays is None:
                    delays = self._delays()
                await asyncio.sleep(next(delays))

    async def _keepalive_loop(self) -> None:
        while True:
            try:
                await self._keepalive()
            except Exception as e:  # noqa: BLE001 - the stream works without it
                log.debug("camera keepalive failed: %s", e)
            await asyncio.sleep(self._keepalive_s)

    def _publish(self, frame: bytes) -> None:
        self._latest, self._latest_at = frame, time.monotonic()
        for q in self._viewers:
            if q.full():
                q.get_nowait()
            q.put_nowait(frame)
        for fut in self._snaps:
            if not fut.done():
                fut.set_result(frame)
