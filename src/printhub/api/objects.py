"""Object map for a plate: the objects, their outlines and which are printing on the current layer.

View only: excluding a part mid-print needs a G-code console the stock firmware does not expose.
Sources: PrintEase 3D's own slice file, a slice PrintEase 3D sent under that printer file name, or a
printer file downloaded once (cached in data/objects/). Never downloaded while printing."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import auth
from ..objectmap import objects_on_layer, parse_objects
from . import files, slices

router = APIRouter(prefix="/api")
_STORED_STL = ("source", "source.stl")


def _parse_file(path: Path) -> dict:
    return parse_objects(path.read_text(encoding="utf-8", errors="replace"))


def _cached(cache: Path, version: str) -> dict | None:
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and data.get("version") == version and isinstance(data.get("map"), dict):
        return data["map"]
    return None


def _store(cache: Path, version: str, parsed: dict) -> None:
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"version": version, "map": parsed}), encoding="utf-8")


def _answer(request: Request, parsed: dict, filename: str | None) -> dict:
    """Add the current layer and the objects printing on it, when this file is the active print."""
    st = request.app.state.link.state
    layer = st.layer if filename and st.filename == filename and st.state in ("printing", "paused") else None
    objects = parsed.get("objects") or []
    if any(o.get("name") in _STORED_STL for o in objects) and filename:
        # an STL is stored as source.stl, so the slicer labelled its part "source": say the model's name
        lib = request.app.state.library
        sl = lib.slice_by_printer_filename(filename)
        model = lib.get(sl["model_id"]) if sl else None
        if model:
            parsed = {**parsed, "objects": [{**o, "name": model["name"]} if o.get("name") in _STORED_STL else o for o in objects]}
    return {**parsed, "layer": layer, "printing": objects_on_layer(parsed, layer)}


def _cache_path(request: Request, key: str) -> Path:
    return request.app.state.settings.data_dir / "objects" / f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.json"


async def _from_gcode(request: Request, path: Path, key: str) -> dict:
    version = f"{path.stat().st_size}:{int(path.stat().st_mtime)}"
    cache = _cache_path(request, key)
    if (hit := _cached(cache, version)) is not None:
        return hit
    parsed = await asyncio.to_thread(_parse_file, path)
    _store(cache, version, parsed)
    return parsed


@router.get("/slices/{slice_id}/objects")
async def slice_objects(slice_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    s = slices._slice(request, slice_id)
    parsed = await _from_gcode(request, slices._slice_gcode(request, s), f"slice:{slice_id}")
    return _answer(request, parsed, s.get("printer_filename"))


@router.get("/files/{name}/objects")
async def file_objects(name: str, request: Request, size: int | None = None, create_time: int | None = None,
                       p: auth.Principal = Depends(auth.require_session)) -> dict:
    files.check_name(name)
    local = request.app.state.library.slice_by_printer_filename(name)
    if local and local["status"] == "done":
        gcodes = sorted(request.app.state.slicer.slice_dir(local["model_id"], local["id"]).glob("*.gcode"))
        if gcodes:
            return _answer(request, await _from_gcode(request, gcodes[0], f"slice:{local['id']}"), name)
    version = f"{size}:{create_time}" if size is not None or create_time is not None else ""
    cache = _cache_path(request, f"file:{name}")
    if (hit := _cached(cache, version)) is not None:
        return _answer(request, hit, name)
    busy = HTTPException(409, "the object map can be read when the printer isn't printing")
    if files._busy(request):
        raise busy
    tmp = request.app.state.settings.data_dir / "tmp" / f"{cache.stem}.gcode"
    async with files._lock(request):
        if (hit := _cached(cache, version)) is not None:
            return _answer(request, hit, name)
        if files._busy(request):
            raise busy
        try:
            await files._download(request, name, tmp)
            parsed = await asyncio.to_thread(_parse_file, tmp)
        finally:
            tmp.unlink(missing_ok=True)
        _store(cache, version, parsed)
    return _answer(request, parsed, name)
