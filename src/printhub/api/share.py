"""The app's side of camera sharing: make, show and stop the link. App only, never the MCP."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import auth
from ..db import log_action
from ..share import MAX_VIEWERS

router = APIRouter(prefix="/api/share")
FUNNEL_PORT = 8443  # where Tailscale Funnel publishes the share server


class NewShare(BaseModel):
    duration: Literal["1h", "print", "24h"]


def _view(request: Request) -> dict:
    shares, settings = request.app.state.shares, request.app.state.settings
    share = shares.current()
    if share is None:
        return {"share": None, "max_viewers": MAX_VIEWERS}
    base = settings.share_url.rstrip("/") or f"https://{request.url.hostname}:{FUNNEL_PORT}"
    return {"share": {"url": f"{base}/s/{share.token}", "duration": share.duration,
                      "expires_at": share.expires, "viewers": shares.viewers},
            "max_viewers": MAX_VIEWERS}


@router.get("")
def show(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    return _view(request)


@router.post("")
def start(body: NewShare, request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    try:
        request.app.state.shares.create(body.duration)
    except ValueError as e:
        raise HTTPException(409, str(e))
    log_action(request.app.state.db, "share_camera", {"duration": body.duration}, p.source, True)
    return _view(request)


@router.delete("")
def stop(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    request.app.state.shares.stop()
    log_action(request.app.state.db, "stop_sharing", {}, p.source, True)
    return _view(request)
