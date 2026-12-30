"""WS /ws: full printer state on connect, then every change."""

from __future__ import annotations

import asyncio
import contextlib

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from .. import auth
from .status import state_json

router = APIRouter()


@router.websocket("/ws")
async def ws(websocket: WebSocket) -> None:
    if await auth.authenticate_ws(websocket) is None:
        return
    await websocket.accept()
    link = websocket.app.state.link
    q = link.subscribe()  # first item is the current state

    async def pump() -> None:
        while True:
            await websocket.send_json(state_json(await q.get()))

    async def until_closed() -> None:  # notice a closed socket even when nothing changes
        while (await websocket.receive())["type"] != "websocket.disconnect":
            pass

    tasks = [asyncio.create_task(pump()), asyncio.create_task(until_closed())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        link.unsubscribe(q)
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
                await t
