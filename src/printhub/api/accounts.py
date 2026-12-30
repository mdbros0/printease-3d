"""Sign in to Bambu Cloud (MakerWorld downloads) and a Prusa account (Printables downloads)."""

from __future__ import annotations

import asyncio
import json
import re
import sys

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import auth, bambu, prusa, prusa_link
from ..browse import BrowseError, Thingiverse
from ..setup.app import is_local

router = APIRouter(prefix="/api/accounts/bambu")


class LoginBody(BaseModel):
    email: str
    password: str = ""
    code: str = ""


class StartBody(BaseModel):
    borrow: bool = False    # the person agreed to take the sign-in links over from PrusaSlicer for a moment


class TokenBody(BaseModel):
    token: str


def _client(request: Request) -> httpx.AsyncClient:
    c = getattr(request.app.state, "browse_http", None)
    if c is None:
        c = request.app.state.browse_http = httpx.AsyncClient(follow_redirects=True)
    return c


@router.get("")
async def status(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return {"connected": bambu.token(request.app.state.settings.data_dir) is not None}


@router.post("/login")
async def login(body: LoginBody, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    try:
        return {"status": await bambu.login(_client(request), request.app.state.settings.data_dir, body.email, body.password, body.code.strip())}
    except bambu.BambuError as e:
        raise HTTPException(400, str(e))


@router.delete("")
async def logout(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    bambu.logout(request.app.state.settings.data_dir)
    return {"connected": False}


printables = APIRouter(prefix="/api/accounts/printables")


def _give_back_if_idle(d) -> None:
    if prusa.pending(d) is None:  # finished, or given up on
        prusa_link.give_back(d)


@printables.get("")
async def printables_status(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    d = request.app.state.settings.data_dir
    _give_back_if_idle(d)
    return {"connected": prusa.connected(d)}


@printables.post("/start")
async def printables_start(request: Request, body: StartBody | None = None, p: auth.Principal = Depends(auth.require_session)) -> dict:
    d = request.app.state.settings.data_dir
    if sys.platform != "win32":
        raise HTTPException(409, "This sign-in only works on Windows so far. Download in your browser instead.")
    if not prusa_link.is_ours(d):
        if not is_local(request):
            port = request.app.state.settings.port
            raise HTTPException(409, f"Do this once on the PC that runs PrintEase 3D: open http://localhost:{port} there.")
        if prusa_link.other_program(d) and not (body and body.borrow):
            return {"ask": True}
        d.mkdir(parents=True, exist_ok=True)
        prusa_link.borrow(d)
        asyncio.get_running_loop().call_later(prusa.PENDING_S + 5, _give_back_if_idle, d)  # given up, page closed
    return {"url": prusa.start_sign_in(d)}


@printables.delete("")
async def printables_logout(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    prusa.logout(request.app.state.settings.data_dir)
    return {"connected": False}


thingiverse = APIRouter(prefix="/api/accounts/thingiverse")


def _tv_file(request: Request):
    return request.app.state.settings.data_dir / "thingiverse.json"


@thingiverse.get("")
async def thingiverse_status(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    try:
        Thingiverse(None, request.app.state.settings.data_dir).token()
        return {"connected": True}
    except BrowseError:
        return {"connected": False}


@thingiverse.put("")
async def thingiverse_save(body: TokenBody, request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    token = body.token.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", token):
        raise HTTPException(400, "That does not look like an App Token. Copy the whole token from Thingiverse.")
    f = _tv_file(request)
    f.write_text(json.dumps({"token": token}), encoding="utf-8")
    return {"connected": True}


@thingiverse.delete("")
async def thingiverse_forget(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    _tv_file(request).unlink(missing_ok=True)
    return {"connected": False}
