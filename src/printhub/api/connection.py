"""Me > Phone and Me > Printer connection (after setup)."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from .. import auth, phone
from ..config import save_printer
from ..setup import find
from ..setup.tools import SetupError

router = APIRouter(prefix="/api")


@router.get("/phone")
async def phone_status(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    return await asyncio.to_thread(phone.status, request.app.state.settings.port)


@router.post("/phone")
async def phone_enable(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    try:
        return await asyncio.to_thread(phone.enable, request.app.state.settings.port)
    except phone.PhoneError as e:
        raise HTTPException(502, str(e))


@router.get("/printer-connection")
def connection(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    s = request.app.state
    return {"host": s.settings.printer_host, "online": s.link.state.online, "tools": s.prep.status()}


@router.post("/printer-connection/tools")
def repair(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    request.app.state.prep.start()
    return request.app.state.prep.status()


@router.post("/printer-connection/find")
async def find_printer(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    return {"found": await find.find(request.app.state.settings.printer_host)}


@router.post("/printer-connection")
async def change(request: Request, body: dict = Body(...), p: auth.Principal = Depends(auth.require_app)) -> dict:
    """Test the new address, save it and reconnect. An empty code keeps the one in use."""
    s = request.app.state
    if s.link.state.online and s.link.state.state not in ("idle", "offline"):
        raise HTTPException(409, "The printer is busy. Change this when it is idle.")
    host = str(body.get("host") or "").strip()
    code = str(body.get("code") or "").strip() or s.settings.token
    try:
        info = await asyncio.to_thread(find.check, host, code)
    except SetupError as e:
        raise HTTPException(400, str(e))
    save_printer(s.settings, host, code)
    s.restart()
    return info
