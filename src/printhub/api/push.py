"""Web Push routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .. import auth
from ..events import Event

router = APIRouter(prefix="/api/push")


class Unsubscribe(BaseModel):
    endpoint: str


@router.get("/key")
def key(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return {"key": request.app.state.push.public_key()}


@router.post("/subscribe")
async def subscribe(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    try:
        request.app.state.push.subscribe(await request.json())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/unsubscribe")
def unsubscribe(body: Unsubscribe, request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    request.app.state.push.unsubscribe(body.endpoint)
    return {"ok": True}


@router.get("/prefs")
def prefs(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return request.app.state.push.prefs()


@router.put("/prefs")
async def set_prefs(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    try:
        return request.app.state.push.set_prefs(await request.json())
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/test")
async def test(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    snap = await request.app.state.camera.snapshot(timeout=5)
    return await request.app.state.push.notify(Event("test", "PrintEase 3D", "Notifications work"), snap)


@router.get("/snap/{token}.jpg")
def snap(token: str, request: Request):
    # No session: the OS loads notification images without our cookie. The token is 128 random bits.
    path = request.app.state.push.snapshot_path(token)
    if path is None or not path.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})
