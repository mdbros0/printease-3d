"""Projects: named, ordered lists of plates to print, with status from History."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import auth

router = APIRouter(prefix="/api/projects")


def _call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except KeyError:
        raise HTTPException(404, "no such project, item or model") from None
    except (TypeError, ValueError) as e:
        raise HTTPException(422, str(e)) from None


def _p(request: Request):
    return request.app.state.projects


@router.get("")
async def list_projects(request: Request, p: auth.Principal = Depends(auth.require_session)) -> list[dict]:
    return _p(request).list()


@router.post("")
async def create(body: dict, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return _call(_p(request).create, body.get("name"), body.get("notes", ""))


@router.get("/{pid}")
async def get(pid: int, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return _call(_p(request).get, pid)


@router.patch("/{pid}")
async def update(pid: int, body: dict, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return _call(_p(request).update, pid, **body)


@router.delete("/{pid}")
async def delete(pid: int, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    _call(_p(request).delete, pid)
    return {"ok": True}


@router.post("/{pid}/items")
async def add_item(pid: int, body: dict, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return _call(_p(request).add_item, pid, body.get("model_id"), body.get("plate"), body.get("copies", 1))


@router.patch("/{pid}/items/{iid}")
async def update_item(pid: int, iid: int, body: dict, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return _call(_p(request).update_item, pid, iid, **body)


@router.delete("/{pid}/items/{iid}")
async def delete_item(pid: int, iid: int, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    _call(_p(request).delete_item, pid, iid)
    return {"ok": True}
