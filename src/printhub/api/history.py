"""Print history: past prints with snapshots and timelapse, and getting a past file ready to print again."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .. import auth
from ..cc2 import methods
from ..cc2.link import PrinterError, PrinterTimeout
from . import files
from .slices import PRINTING_MSG, plate_thumbnail_fallback, start_payload

router = APIRouter(prefix="/api/history")

GONE_MSG = "This file is no longer on the printer and wasn't sliced in PrintEase 3D"
TIMELAPSE_CACHE_S = 60
MATCH_WINDOW_S = 600


async def _timelapses(request: Request, refresh: bool = False) -> list[dict]:
    """The printer's 1036 list: one request in flight at a time, the last reply cached for a minute
    (and reused if the printer cannot answer). `refresh` (the button) skips the minute."""
    s = request.app.state
    lock = getattr(s, "_history_lock", None)
    if lock is None:
        lock = s._history_lock = asyncio.Lock()
    async with lock:  # callers queued behind a running read find its fresh reply in the cache
        cached = getattr(s, "_history_timelapses", None)
        if cached and not refresh and time.monotonic() - cached[0] < TIMELAPSE_CACHE_S:
            return cached[1]
        try:
            items = await files._timelapses(request)
        except HTTPException:
            return cached[1] if cached else []
        s._history_timelapses = (time.monotonic(), items)
        return items


def _epoch(started: str) -> float | None:
    try:
        return datetime.fromisoformat(started).timestamp()
    except (TypeError, ValueError):
        return None


def _begin(t: dict) -> float | None:
    b = t.get("begin_time")
    if not isinstance(b, (int, float)):
        return None
    return b / 1000 if b > 1e11 else b


def clock_offset(rows: list[dict], items: list[dict]) -> float:
    """Seconds the printer's clock is ahead of ours (it is unsynchronised; a factory clock can be hours off).
    Median of each row's nearest same-file gap, kept only when most rows agree within the match window."""
    gaps = []
    for row in rows:
        t0 = _epoch(row["started"])
        near = [b - t0 for t in items if t.get("task_name") == row["filename"] and (b := _begin(t)) is not None
                and t0 is not None]
        if near:
            gaps.append(min(near, key=abs))
    if len(gaps) < 2:
        return 0.0
    gaps.sort()
    med = gaps[len(gaps) // 2]
    agree = sum(1 for g in gaps if abs(g - med) <= MATCH_WINDOW_S)
    return float(med) if abs(med) > MATCH_WINDOW_S and agree * 2 > len(gaps) else 0.0


def _match_timelapse(row: dict, items: list[dict], offset: float = 0.0) -> dict | None:
    t0 = _epoch(row["started"])
    if t0 is None:
        return None
    best = None
    for t in items:
        b = _begin(t)
        if t.get("task_name") != row["filename"] or b is None:
            continue
        gap = abs(b - offset - t0)
        if gap <= MATCH_WINDOW_S and (best is None or gap < best[0]):
            best = (gap, t)
    if best is None:
        return None
    t = best[1]
    return {"name": t["name"], "ready": t["ready"], "url": f"/api/timelapses/{quote(t['name'])}"}


def _present(request: Request, row: dict, timelapses: list[dict], offset: float = 0.0) -> dict:
    lib = request.app.state.library
    sl = lib.get_slice(row["slice_id"]) if row["slice_id"] else None
    model = lib.get(sl["model_id"]) if sl else None
    return {**row, "name": model["name"] if model else row["filename"],
            "snapshots": {k: f"/api/history/{row['id']}/snapshot/{k}" for k in row["snapshots"]},
            "timelapse": _match_timelapse(row, timelapses, offset),
            "cost": request.app.state.costs.cost_of(row["id"]),
            "estimated_s": request.app.state.estimates.of(row["id"], row["slice_id"])}


@router.get("")
async def history(request: Request, limit: int = 50, refresh: bool = False,
                  p: auth.Principal = Depends(auth.require_session)) -> list[dict]:
    rows = request.app.state.history.recent(max(1, min(limit, 500)))
    items = await _timelapses(request, refresh) if rows else []
    off = clock_offset(rows, items)
    return [_present(request, r, items, off) for r in rows]


@router.get("/current")
async def current(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict | None:
    return request.app.state.history.current()


@router.get("/{pid}/snapshot/{kind}")
async def snapshot(pid: int, kind: str, request: Request, p: auth.Principal = Depends(auth.require_session)):
    path = request.app.state.history.snapshot_path(pid, kind)
    if path is None:
        raise HTTPException(404, "no such snapshot")
    return FileResponse(path, media_type="image/jpeg")


@router.post("/{pid}/reprint")
async def reprint(pid: int, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Make the file of a past print ready on the printer and return what the start screen needs.
    Never starts a print."""
    s = request.app.state
    row = s.history.get(pid)
    if row is None:
        raise HTTPException(404, "no such print")
    if files._busy(request):
        raise HTTPException(409, PRINTING_MSG)
    name = row["filename"]
    sl = s.library.get_slice(row["slice_id"]) if row["slice_id"] else None
    if sl is None:
        sl = s.library.slice_by_printer_filename(name)

    def slot_map(tools: set) -> list[dict]:
        if row["slot_map"]:
            return row["slot_map"]
        trays = (sl or {}).get("tool_trays") or []
        return [{"t": t, "canvas_id": 0, "tray_id": tray} for t, tray in enumerate(trays)
                if tray is not None and (not tools or t in tools)]

    try:
        await s.link.request(*methods.build("file_detail", filename=name))
    except PrinterTimeout as e:
        raise HTTPException(504, f"{e}; try again in a moment")
    except PrinterError as e:
        if not s.link.state.online or str(e) == "printer offline":
            raise HTTPException(503, "printer offline")
        if sl is None:
            raise HTTPException(409, GONE_MSG)
        gcodes = sorted(s.slicer.slice_dir(sl["model_id"], sl["id"]).glob("*.gcode"))
        if not gcodes:
            raise HTTPException(409, GONE_MSG)
        data = await asyncio.to_thread(gcodes[0].read_bytes)
        try:
            await files.upload_bytes(request, name, data, p)
        except HTTPException as e2:
            if e2.status_code == 409 and str(e2.detail).startswith(files.BUSY):
                raise HTTPException(409, PRINTING_MSG)
            raise
        await asyncio.to_thread(plate_thumbnail_fallback, request, name, sl["model_id"], sl["plate"], gcodes[0],
                                (sl.get("settings") or {}).get("colours"))
    return await start_payload(request, name, slot_map)


class OutcomeBody(BaseModel):
    outcome: str
    tags: list[str] = []
    note: str = ""


@router.put("/{pid}/outcome")
async def set_outcome(pid: int, body: OutcomeBody, request: Request,
                      p: auth.Principal = Depends(auth.require_session)) -> dict:
    try:
        return request.app.state.history.set_outcome(pid, body.outcome, body.tags, body.note)
    except KeyError:
        raise HTTPException(404, "no such print") from None
    except ValueError as e:
        raise HTTPException(409 if str(e) == "still printing" else 422, str(e)) from None


@router.delete("/{pid}/outcome")
async def clear_outcome(pid: int, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    request.app.state.history.clear_outcome(pid)
    return {"ok": True}
