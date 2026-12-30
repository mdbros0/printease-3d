"""Maintenance reminders: list, add, edit, delete own tasks, mark done."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import auth

router = APIRouter(prefix="/api/maintenance")


def _call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except KeyError:
        raise HTTPException(404, "no such task") from None
    except PermissionError as e:
        raise HTTPException(409, str(e)) from None
    except (TypeError, ValueError) as e:
        raise HTTPException(422, str(e)) from None


@router.get("")
async def list_tasks(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    m = request.app.state.maintenance
    return {"hours": m.hours(), "tasks": m.list()}


@router.post("")
async def add(body: dict, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return _call(request.app.state.maintenance.add, body.get("name"), body.get("interval_h"))


@router.patch("/{tid}")
async def update(tid: int, body: dict, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return _call(request.app.state.maintenance.update, tid, **body)


@router.delete("/{tid}")
async def delete(tid: int, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    _call(request.app.state.maintenance.delete, tid)
    return {"ok": True}


@router.post("/{tid}/done")
async def done(tid: int, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return _call(request.app.state.maintenance.done, tid)
