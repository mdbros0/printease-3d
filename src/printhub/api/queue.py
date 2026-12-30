"""The print queue ("Up next"). Preparing an entry makes its file ready on the printer and returns what the start
screen needs; it never starts a print."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import auth
from ..cc2 import methods
from ..cc2.link import PrinterError, PrinterTimeout
from . import files
from .slices import PRINTING_MSG, send_slice, start_payload

router = APIRouter(prefix="/api/queue")
GONE_MSG = "This file is no longer on the printer; remove it from the queue"


def _call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except KeyError:
        raise HTTPException(404, "no such queue entry or slice") from None
    except (TypeError, ValueError) as e:
        raise HTTPException(422, str(e)) from None


def _last_print(request: Request) -> dict | None:
    rows = request.app.state.history.recent(1)
    if not rows or rows[0]["ended"] is None:
        return None
    r = rows[0]
    lib = request.app.state.library
    sl = lib.get_slice(r["slice_id"]) if r["slice_id"] else None
    model = lib.get(sl["model_id"]) if sl else None
    return {"id": r["id"], "name": model["name"] if model else r["filename"], "result": r["result"],
            "rated": r.get("outcome") is not None}


@router.get("")
async def list_queue(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return {"entries": request.app.state.queue.list(), "last_print": _last_print(request)}


@router.post("")
async def add(body: dict, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    allowed = {"slice_id", "filename", "slot_map", "timelapse", "bed_level", "label"}
    if set(body) - allowed:
        raise HTTPException(422, f"unknown fields: {', '.join(sorted(set(body) - allowed))}")
    return _call(request.app.state.queue.add, **body)


@router.patch("/{qid}")
async def update(qid: int, body: dict, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return _call(request.app.state.queue.update, qid, **body)


@router.delete("/{qid}")
async def delete(qid: int, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    _call(request.app.state.queue.delete, qid)
    return {"ok": True}


@router.post("/{qid}/prepare")
async def prepare(qid: int, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    entry = _call(request.app.state.queue.get, qid)
    if files._busy(request):
        raise HTTPException(409, PRINTING_MSG)
    if entry["slice_id"]:
        out = await send_slice(entry["slice_id"], request, p)
    else:
        name = entry["filename"]
        try:
            await request.app.state.link.request(*methods.build("file_detail", filename=name))
        except PrinterTimeout as e:
            raise HTTPException(504, f"{e}; try again in a moment") from None
        except PrinterError as e:
            if not request.app.state.link.state.online or str(e) == "printer offline":
                raise HTTPException(503, "printer offline") from None
            raise HTTPException(409, GONE_MSG) from None
        out = await start_payload(request, name, lambda tools: entry["slot_map"])
    if entry["slot_map"]:
        out["slot_map"] = entry["slot_map"]
    return {**out, "timelapse": entry["timelapse"], "bed_level": entry["bed_level"], "queue_id": qid}
