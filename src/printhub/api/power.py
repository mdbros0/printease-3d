"""Printer on/off. PrintEase 3D has no plug of its own: it asks Home Assistant (one MQTT message), whose scripts switch it
and check again (off only while PrintEase 3D says it is safe: power_rules.power_block)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, StrictBool

from .. import auth
from ..db import log_action
from ..power_rules import power_block

router = APIRouter(prefix="/api")


class PowerBody(BaseModel):
    on: StrictBool


@router.post("/power")
def power(body: PowerBody, request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    s = request.app.state
    ha = getattr(s, "ha", None)
    if not ha:
        raise HTTPException(409, "switching the printer needs the Home Assistant connection, which is not set up")
    why = None if body.on else power_block(s)
    if why:
        log_action(s.db, "power", {"on": body.on}, p.source, False, error=why)
        raise HTTPException(409, f"Not turned off: {why}")
    ok = ha.power(body.on)
    log_action(s.db, "power", {"on": body.on}, p.source, ok, error=None if ok else "Home Assistant not reachable")
    if not ok:
        if getattr(ha, "refused", False):
            raise HTTPException(503, "Home Assistant refused the saved user name or password, so nothing was switched")
        raise HTTPException(503, "Can't reach Home Assistant, so nothing was switched")
    return {"asked": True}
