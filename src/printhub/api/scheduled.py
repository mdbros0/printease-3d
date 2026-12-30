"""Start later / finish by. Scheduling needs the person to confirm the bed is clear and will stay clear."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import auth

router = APIRouter(prefix="/api/scheduled")


@router.get("")
async def list_scheduled(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    s = request.app.state.scheduler
    return {"waiting": s.waiting(), "recent": s.list()}


@router.post("")
async def schedule(body: dict, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    if p.source != "app":
        raise HTTPException(403, "only the PrintEase 3D app can schedule a print")
    if body.get("bed_clear") is not True:
        raise HTTPException(400, "confirm the bed is clear and will stay clear until then")
    allowed = {"payload", "start_at", "finish_at", "duration_s", "bed_clear"}
    if set(body) - allowed:
        raise HTTPException(422, f"unknown fields: {', '.join(sorted(set(body) - allowed))}")
    try:
        return request.app.state.scheduler.schedule(body.get("payload"), bed_clear=True, start_at=body.get("start_at"),
                                                    finish_at=body.get("finish_at"), duration_s=body.get("duration_s"))
    except PermissionError as e:
        raise HTTPException(409, str(e)) from None
    except (TypeError, ValueError) as e:
        raise HTTPException(422, str(e)) from None


@router.delete("/{sid}")
async def cancel(sid: int, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    try:
        return request.app.state.scheduler.cancel(sid)
    except KeyError:
        raise HTTPException(404, "no such scheduled print") from None
    except PermissionError as e:
        raise HTTPException(409, str(e)) from None
