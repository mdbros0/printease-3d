"""Totals over past prints (counts, hours, filament, cost, success rate) and the cost settings."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import auth
from ..library.store import model_part

TOP = 10

router = APIRouter(prefix="/api/stats")


@router.get("")
async def stats(request: Request, range: str = "30d", p: auth.Principal = Depends(auth.require_session)) -> dict:  # noqa: A002
    try:
        out = request.app.state.costs.stats(range)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    lib = request.app.state.library
    names: dict[str, int] = {}
    for t in out.pop("top"):
        sl = lib.get_slice(t["slice_id"]) if t["slice_id"] else None
        model = lib.get(sl["model_id"]) if sl else None
        name = model["name"] if model else model_part(t["filename"])   # deleted model: each re-slice has its own file name
        names[name] = names.get(name, 0) + t["prints"]
    out["top_models"] = [{"name": n, "prints": k} for n, k in sorted(names.items(), key=lambda kv: -kv[1])[:TOP]]
    out["timing"] = request.app.state.estimates.compare(request.app.state.costs.since(range))
    return out


@router.get("/extra")
async def extra(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """How much longer than the slicer's time prints usually take, for the start screen and "finish by"."""
    return request.app.state.estimates.extra()


@router.get("/settings")
async def get_settings(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return request.app.state.costs.settings()


@router.put("/settings")
async def put_settings(body: dict, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    try:
        return request.app.state.costs.save_settings(body)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.post("/backfill")
async def price_past_prints(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Price finished prints that have no cost yet, at today's prices (marked as estimates)."""
    return request.app.state.costs.backfill()
