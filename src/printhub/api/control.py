"""POST /api/control/{action}: every printer command goes through the safety Gate."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import auth
from ..cc2.link import PrinterError, PrinterTimeout
from ..errors import ApiError
from ..safety import APP_ONLY, SafetyError

router = APIRouter(prefix="/api")


class ControlBody(BaseModel):
    params: dict = Field(default_factory=dict)
    request_id: str | None = None


async def run_gate(request: Request, action: str, params: dict, p: auth.Principal,
                   request_id: str | None = None) -> dict:
    """Gate.run with errors mapped to HTTP. The Gate audits every call, refusals included."""
    link = request.app.state.link
    try:
        return await request.app.state.gate.run(action, params, p.source, request_id=request_id)
    except SafetyError as e:
        if p.source != "app" and action in APP_ONLY:
            raise ApiError(403, str(e), "app_only")
        if not link.state.online:
            raise ApiError(503, "printer offline", "printer_offline")
        raise ApiError(409, str(e), e.code)
    except PrinterTimeout as e:
        raise ApiError(504, f"{e}; the printer may still be doing it - check its status before retrying", "printer_timeout")
    except PrinterError as e:
        if not link.state.online or str(e) == "printer offline":
            raise ApiError(503, "printer offline", "printer_offline")
        raise ApiError(502, str(e), "printer_error")


@router.post("/control/{action}")
async def control(action: str, request: Request, body: ControlBody | None = Body(None),
                  p: auth.Principal = Depends(auth.require_session)) -> dict:
    body = body or ControlBody()
    hist = request.app.state.history
    noted = False
    if action == "start" and p.source == "app":  # before the command: the printer may report "printing" first
        sm = body.params.get("slot_map")
        fn = body.params.get("filename")
        if isinstance(fn, str) and isinstance(sm, list) and all(isinstance(m, dict) for m in sm):
            hist.note_start(fn, sm)
            noted = True
    try:
        result = await run_gate(request, action, body.params, p, body.request_id)
    except HTTPException as e:
        if noted and e.status_code != 504:  # a timeout may still have started the print: keep the note
            hist.forget_note()
        raise
    except Exception:
        if noted:
            hist.forget_note()
        raise
    return {"ok": True, "result": result}
