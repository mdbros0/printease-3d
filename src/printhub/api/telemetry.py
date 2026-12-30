"""Telemetry history for the charts."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from .. import auth
from ..telemetry import history

router = APIRouter(prefix="/api")


@router.get("/telemetry")
def get_telemetry(request: Request, hours: int = Query(12, ge=1, le=24),
                  p: auth.Principal = Depends(auth.require_session)) -> dict:
    return history(request.app.state.db, hours)
