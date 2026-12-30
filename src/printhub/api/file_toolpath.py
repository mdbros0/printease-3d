"""Toolpath of a printer file, for the live layer view on the job card.

Sources, in order: a done PrintEase 3D slice sent under that file name; the local copy kept at
upload (library/gcode_store); otherwise one download, only while the printer is idle, which is
then kept like an upload. Busy and unknown: 409. Never parsed on the event loop."""

from __future__ import annotations

import asyncio
import hashlib
import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from .. import auth
from ..cc2 import methods
from ..library.toolpath import write_toolpath
from . import files

router = APIRouter(prefix="/api")

BUSY = "The layer view needs the file; it can be read when the printer isn't printing"


_COLOURS = re.compile(rb"^; filament_colour = (.*)$", re.M)
_HEX = re.compile(r"#[0-9A-Fa-f]{6}")


def _colours(gcode: Path) -> str | None:
    """The slicer's filament colours (`; filament_colour = #000000;#FFFFFF`, in Orca's config block at
    the end), one per tool, upper-case; a value that isn't #RRGGBB is left empty. None if absent."""
    with gcode.open("rb") as f:
        f.seek(max(0, f.seek(0, 2) - 512 * 1024))
        m = _COLOURS.search(f.read())
    if not m:
        return None
    vals = m.group(1).decode("ascii", "replace").strip().split(";")
    return ";".join(v.strip().upper() if _HEX.fullmatch(v.strip()) else "" for v in vals)


async def _build(gcode: Path, dest: Path) -> FileResponse:
    if not dest.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            await asyncio.to_thread(write_toolpath, gcode, dest)
        except OSError:
            raise HTTPException(500, "could not read the G-code of this file")
    # keyed by file name only: a re-upload under the same name must not come from the browser's cache
    headers = {"Cache-Control": "no-cache"}
    try:
        colours = await asyncio.to_thread(_colours, gcode)
    except OSError:
        colours = None
    if colours is not None:
        headers["X-Filament-Colours"] = colours
    return FileResponse(dest, media_type="application/octet-stream", headers=headers)


async def _printer_size(request: Request, name: str) -> int | None:
    """The file's size as the printer has it (file detail is a status read, fine while printing); None if unknown."""
    try:
        detail = await request.app.state.link.request(*methods.build("file_detail", filename=name))
    except Exception:  # noqa: BLE001 - offline or no such file: fall back to what is kept
        return None
    size = detail.get("size") if isinstance(detail, dict) else None
    return size if isinstance(size, int) and not isinstance(size, bool) else None


async def _local(request: Request, name: str, size: int | None) -> tuple[Path, str] | None:
    """The kept copy, unless the printer has another size for that name: replaced outside PrintEase 3D
    (re-sliced and sent from a desktop slicer). Without a size from the listing, the printer is asked."""
    got = request.app.state.gcode_store.get(name)
    if not got:
        return None
    if size is None:
        size = await _printer_size(request, name)
    if size is not None and got[0].stat().st_size != size:
        return None
    return got


async def _from_local(request: Request, got: tuple[Path, str]) -> FileResponse:
    path, sha = got
    dest = request.app.state.settings.data_dir / "toolpaths" / f"local-{sha[:32]}.bin.gz"
    return await _build(path, dest)


@router.get("/files/{name}/toolpath")
async def file_toolpath(name: str, request: Request, size: int | None = None, create_time: int | None = None,
                        p: auth.Principal = Depends(auth.require_session)):
    files.check_name(name)
    s = request.app.state
    local = s.library.slice_by_printer_filename(name)
    if local and local["status"] == "done":
        gcodes = sorted(s.slicer.slice_dir(local["model_id"], local["id"]).glob("*.gcode"))
        if gcodes:
            return await _build(gcodes[0], gcodes[0].parent / "toolpath.bin.gz")
    if got := await _local(request, name, size):
        return await _from_local(request, got)
    busy = HTTPException(409, BUSY)
    if files._busy(request):
        raise busy
    async with files._lock(request):
        if got := await _local(request, name, size):
            return await _from_local(request, got)
        if files._busy(request):  # a print may have started while this request waited
            raise busy
        tmp = s.settings.data_dir / "tmp" / f"toolpath-{hashlib.sha256(name.encode()).hexdigest()[:32]}.gcode"
        try:
            await files._download(request, name, tmp)
            data = await asyncio.to_thread(tmp.read_bytes)
        finally:
            tmp.unlink(missing_ok=True)
        await asyncio.to_thread(s.gcode_store.put, name, data)
        got = s.gcode_store.get(name)
    return await _from_local(request, got)
