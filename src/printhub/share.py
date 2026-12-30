"""Camera share links: one active link at a time, stored so it survives a restart.

A link ends when it is stopped, replaced, or its time is up. A "print" link also ends with the
print it was made for. Ended rows are kept so an old link can say "This stream has ended" while a
made-up token gets nothing.
"""

from __future__ import annotations

import asyncio
import contextlib
import secrets
import sqlite3
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass

from .cc2.state import PrinterState

# seconds each choice lasts; "print" ends with the print, the week only catches an end never seen
DURATIONS = {"1h": 3600, "print": 7 * 86400, "24h": 86400}
MAX_VIEWERS = 5
CHECK_S = 0.5  # how soon a viewer is cut when the camera is sending nothing
PRINT_STATES = ("printing", "paused")


@dataclass(frozen=True)
class Share:
    token: str
    duration: str
    expires: float
    filename: str | None  # the print a "print" link belongs to


def _print_over(share: Share, s: PrinterState) -> bool:
    if share.duration != "print" or not s.online:  # offline says nothing about the print
        return False
    return s.state not in PRINT_STATES or bool(s.filename and s.filename != share.filename)


class Shares:
    def __init__(self, db: sqlite3.Connection, state: Callable[[], PrinterState],
                 clock: Callable[[], float] = time.time) -> None:
        self.db, self._state, self._clock = db, state, clock
        self.viewers = 0

    def create(self, duration: str) -> Share:
        s = self._state()
        if duration == "print" and not (s.online and s.state in PRINT_STATES and s.filename):
            raise ValueError("nothing is printing; pick 1 hour or 24 hours")
        share = Share(secrets.token_urlsafe(32), duration, self._clock() + DURATIONS[duration],
                      s.filename if duration == "print" else None)
        self.stop()
        self.db.execute("insert into shares (token, duration, expires, filename, ended) values (?,?,?,?,0)",
                        (share.token, share.duration, share.expires, share.filename))
        return share

    def stop(self) -> None:
        self.db.execute("update shares set ended=1 where ended=0")

    def known(self, token: str) -> bool:
        return self.db.execute("select 1 from shares where token=?", (token,)).fetchone() is not None

    def alive(self, token: str) -> bool:
        share = self.current()
        return share is not None and secrets.compare_digest(share.token.encode(), token.encode())

    def current(self) -> Share | None:
        row = self.db.execute("select token, duration, expires, filename from shares where ended=0").fetchone()
        if not row:
            return None
        share = Share(*row)
        if self._clock() >= share.expires or _print_over(share, self._state()):
            self.stop()
            return None
        return share

    def feed(self, s: PrinterState) -> None:
        """Every published state, so a print link ends even when nobody is looking at it."""
        share = self.current()
        if share and _print_over(share, s):
            self.stop()


async def frames(shares: Shares, camera, token: str) -> AsyncIterator[bytes]:
    """The shared camera's frames for as long as the link is alive."""
    source = camera.subscribe()
    pending: asyncio.Future | None = None
    try:
        while shares.alive(token):
            pending = pending or asyncio.ensure_future(anext(source))
            done, _ = await asyncio.wait({pending}, timeout=CHECK_S)
            if done:
                frame, pending = pending.result(), None
                if shares.alive(token):
                    yield frame
    finally:
        if pending:
            pending.cancel()
            with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration):
                await pending
        await source.aclose()
