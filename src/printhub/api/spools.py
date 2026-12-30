"""Spools: list with slot status, edit, assign to a slot, one-off import, confirm a deduction."""

from __future__ import annotations

import math

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from .. import auth
from ..library.spools import SpoolsExist

router = APIRouter(prefix="/api")


class SpoolIn(BaseModel):
    name: str
    material: str
    colour: str
    start_g: float
    remaining_g: float | None = None


class AssignIn(BaseModel):
    tray_id: int | None = None


class ImportRow(SpoolIn):
    tray_id: int | None = None


class ImportIn(BaseModel):
    rows: list[ImportRow]


class DeductIn(BaseModel):
    grams: dict[str, float]


def _spools(request: Request):
    return request.app.state.spools


def _call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except KeyError:
        raise HTTPException(404, "no such spool")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/spools")
async def list_spools(request: Request, include_archived: bool = False,
                      p: auth.Principal = Depends(auth.require_session)) -> dict:
    sp = _spools(request)
    prices = request.app.state.costs.prices()
    return {"spools": [{**s, "price": prices.get(s["id"])} for s in sp.list(include_archived)],
            "slots": sp.slot_status(list(request.app.state.link.state.canvas))}


@router.post("/spools")
async def create(body: SpoolIn, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return _call(_spools(request).create, body.name, body.material, body.colour, body.start_g, body.remaining_g)


@router.post("/spools/import")
async def import_spools(body: ImportIn, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    try:
        n = _spools(request).import_rows([r.model_dump() for r in body.rows])
    except SpoolsExist as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"imported": n}


@router.get("/spools/{spool_id}/history")
async def spool_history(spool_id: int, request: Request, p: auth.Principal = Depends(auth.require_session)) -> list[dict]:
    """Prints that drew filament from this spool, newest first, with the grams taken from it."""
    spool = _spools(request).get(spool_id)
    if spool is None:
        raise HTTPException(404, "no such spool")
    lib = request.app.state.library
    out = []
    for r in request.app.state.history.recent(500):
        grams = r.get("grams") or {}
        g = (grams.get("by_spool") or {}).get(str(spool_id))
        if g is None and "by_spool" not in grams and spool.get("tray_id") is not None:
            # prints deducted before spools were recorded per print only know the slot: credit the spool now in it
            g = (grams.get("by_tray") or {}).get(str(spool["tray_id"]))
        if g is None:
            continue
        sl = lib.get_slice(r["slice_id"]) if r["slice_id"] else None
        model = lib.get(sl["model_id"]) if sl else None
        out.append({"id": r["id"], "name": model["name"] if model else r["filename"], "started": r["started"],
                    "result": r["result"], "grams": g})
    return out


@router.patch("/spools/{spool_id}")
async def update(spool_id: int, body: dict, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    costs = request.app.state.costs
    has_price = "price" in body
    price = body.pop("price", None)
    row = _call(_spools(request).update, spool_id, **body)
    if has_price:
        _call(costs.set_price, spool_id, price)
    return {**row, "price": costs.price(spool_id)}


@router.post("/spools/{spool_id}/assign")
async def assign(spool_id: int, body: AssignIn, request: Request,
                 p: auth.Principal = Depends(auth.require_session)) -> dict:
    return _call(_spools(request).assign, spool_id, body.tray_id)


@router.post("/history/{pid}/deduct")
async def confirm_deduction(pid: int, body: DeductIn, request: Request,
                            p: auth.Principal = Depends(auth.require_session)) -> dict:
    row = request.app.state.history.get(pid)
    if row is None:
        raise HTTPException(404, "no such print")
    if row["deduction"] != "needs_confirm":
        raise HTTPException(409, "this print's filament use is not waiting for confirmation")
    try:
        grams = {int(k): float(v) for k, v in body.grams.items()}
    except ValueError:
        raise HTTPException(400, "grams must map slot numbers to grams")
    if any(not math.isfinite(g) or g < 0 for g in grams.values()):
        raise HTTPException(400, "grams must be finite and not negative")
    await _spools(request).deduct(pid, grams)
    request.app.state.costs.record(pid)
    return request.app.state.history.get(pid)
