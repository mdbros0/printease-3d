"""Files on the printer, their thumbnails, uploads, deletes, and timelapses.

Every HTTP request to the printer is serialised (PrinterHttp's lock: its server is
single-connection), and downloads are cached in data/ so each file crosses the LAN once.
"""

from __future__ import annotations

import asyncio
import time
import hashlib
import json
import logging
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from .. import auth
from ..cc2.http import PrinterHttpError, extract_thumbnail
from ..cc2.link import PrinterError
from ..gcode_settings import parse_settings
from ..db import log_action
from ..library.store import tool_grams
from ..safety import SafetyError
from .control import run_gate

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)

BUSY = "printer is printing, upload after it finishes"
MAX_UPLOAD = 512 * 1024 * 1024
THUMB_SCAN = 4 * 1024 * 1024  # slicers put thumbnails in the header
PAGE = 100
SETTINGS_TAIL = 2 * 1024 * 1024
GONE_TTL = 600  # seconds before asking again for a file the printer didn't have
_locks: dict[int, asyncio.Lock] = {}
_gone: dict[Path, float] = {}  # thumbnail path -> when it may be asked for again


def check_name(name: str) -> str:
    """A plain file name: no path parts, no hidden/relative names, no control characters.
    Spaces and unicode are fine (the printer stores them as given)."""
    if (not name or len(name) > 255 or name.startswith(".") or "/" in name or "\\" in name
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in name)):
        raise HTTPException(400, "bad file name")
    return name


def _lock(request: Request) -> asyncio.Lock:
    # one download-and-cache at a time, so two viewers of a new thumbnail fetch it once
    return _locks.setdefault(id(request.app), asyncio.Lock())


def _thumb_paths(request: Request, name: str) -> tuple[Path, Path]:
    d = request.app.state.settings.data_dir / "thumbs"
    key = hashlib.sha256(name.encode("utf-8")).hexdigest()[:32]
    return d / f"{key}.png", d / f"{key}.none"


def _save_thumb(request: Request, name: str, gcode: bytes) -> bytes | None:
    png_path, none_path = _thumb_paths(request, name)
    _gone.pop(png_path, None)
    png_path.parent.mkdir(parents=True, exist_ok=True)
    png = extract_thumbnail(gcode[:THUMB_SCAN])
    if png:
        png_path.write_bytes(png)
        none_path.unlink(missing_ok=True)
    else:
        png_path.unlink(missing_ok=True)
        none_path.touch()
    return png


def _drop_thumb(request: Request, name: str) -> None:
    for p in _thumb_paths(request, name):
        p.unlink(missing_ok=True)
    _settings_path(request, name).unlink(missing_ok=True)


def _settings_path(request: Request, name: str) -> Path:
    key = hashlib.sha256(name.encode("utf-8")).hexdigest()[:32]
    return request.app.state.settings.data_dir / "settings" / f"{key}.json"


async def _printer(request: Request, method: int, params: dict) -> dict:
    try:
        return await request.app.state.link.request(method, params)
    except PrinterError as e:
        if not request.app.state.link.state.online or str(e) == "printer offline":
            raise HTTPException(503, "printer offline")
        raise HTTPException(502, str(e))


async def _download(request: Request, file_name: str, dest: Path) -> Path:
    return await _printer_get(request, file_name, request.app.state.http.download, dest)


async def _download_head(request: Request, file_name: str) -> bytes:
    return await _printer_get(request, file_name, request.app.state.http.download_head)


async def _printer_get(request: Request, file_name: str, fn, *args):
    try:
        return await asyncio.to_thread(fn, file_name, *args)
    except PrinterHttpError as e:
        if e.status == 404:
            raise HTTPException(404, f"{file_name} is not on the printer")
        raise HTTPException(502, str(e))


# --- files --------------------------------------------------------------------------------------

@router.get("/files")
async def list_files(request: Request, p: auth.Principal = Depends(auth.require_session)) -> list[dict]:
    out: list[dict] = []
    while len(out) < 5000:
        r = await _printer(request, 1044, {"storage_media": "local", "offset": len(out), "limit": PAGE})
        page = [f for f in r.get("file_list") or [] if isinstance(f, dict) and isinstance(f.get("filename"), str)]
        out += page
        if not page or len(out) >= (r.get("total") or 0):
            break
    seen = request.app.state.history.counts()
    for f in out:
        n, last = seen.get(f["filename"], (0, None))
        if n:  # the printer only counts prints started on its own screen; add the ones PrintEase 3D saw
            f["total_print_times"] = max(int(f.get("total_print_times") or 0), n)
            if last and last > (f.get("last_print_time") or 0):
                f["last_print_time"] = int(last)
        f["thumbnail_url"] = f"/api/files/{quote(f['filename'])}/thumbnail"
        f["tool_grams"] = tool_grams(request.app.state.library.slice_by_printer_filename(f["filename"]))
    return out


@router.get("/storage")
async def storage(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Bytes used and free on the printer's internal storage (method 1048; about 512 MB on the CC2)."""
    r = await _printer(request, 1048, {"storage_media": "local"})
    inner = r.get("internal") if isinstance(r.get("internal"), dict) else r
    total, used = inner.get("total_bytes"), inner.get("used_bytes")
    if not isinstance(total, (int, float)) or not isinstance(used, (int, float)) or total <= 0:
        raise HTTPException(502, "the printer did not report its storage")
    return {"total": int(total), "used": int(used), "free": max(0, int(total - used))}


MIN_REAL_EPOCH = 946684800  # 2000-01-01: an unset printer clock reports 1970, which must never count as "old"


@router.get("/files/cleanup")
async def cleanup_candidates(request: Request, older_than_days: int = 60,
                             p: auth.Principal = Depends(auth.require_session)) -> list[dict]:
    """Dry run: files created more than N days ago. Never the file being printed, and never a file without a real
    creation date. Nothing is deleted here; the app deletes the ones you confirm, one at a time."""
    if not 1 <= older_than_days <= 3650:
        raise HTTPException(400, "older_than_days must be 1 to 3650")
    printing = request.app.state.link.state.filename
    cutoff = time.time() - older_than_days * 86400
    out = []
    for f in await list_files(request, p):
        ct = f.get("create_time")
        if f["filename"] == printing or not isinstance(ct, (int, float)) or ct < MIN_REAL_EPOCH or ct > cutoff:
            continue
        out.append({"filename": f["filename"], "size": f.get("size"), "create_time": int(ct)})
    return sorted(out, key=lambda f: f["create_time"])


@router.get("/files/{name}/thumbnail")
async def thumbnail(name: str, request: Request, p: auth.Principal = Depends(auth.require_session)):
    check_name(name)
    png_path, none_path = _thumb_paths(request, name)
    async with _lock(request):
        if not png_path.exists() and not none_path.exists():
            # History still lists prints whose file was deleted; asking the printer each time stalls the queue
            if _gone.get(png_path, 0) > time.monotonic():
                raise HTTPException(404, f"{name} is not on the printer")
            try:
                head = await _download_head(request, name)
            except HTTPException as e:
                if e.status_code == 404:
                    _gone[png_path] = time.monotonic() + GONE_TTL
                raise
            _save_thumb(request, name, head)
    if not png_path.exists():
        raise HTTPException(404, "this file has no thumbnail")
    return FileResponse(png_path, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


def _cached_settings(cache: Path, version: str) -> dict | None:
    """The cached settings if they belong to this version of the file ("" = any), else None."""
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("settings"), dict):
        return None
    if version and data.get("version") != version:
        return None
    return data["settings"]


def _busy(request: Request) -> bool:
    return request.app.state.link.state.state in ("printing", "paused")


@router.get("/files/{name}/settings")
async def settings(name: str, request: Request, size: int | None = None, create_time: int | None = None,
                   p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Print settings of a file on the printer. Slicers write them at the end of the G-code, so the
    whole file is downloaded once and the result cached. Not while printing: a download makes the
    printer show "file transferring" and holds its single HTTP connection.

    `size`/`create_time` (from the file list) version the cache, so a file replaced outside
    PrintEase 3D (OrcaSlicer upload, printer screen) is read again."""
    check_name(name)
    version = f"{size}:{create_time}" if size is not None or create_time is not None else ""
    cache = _settings_path(request, name)
    if (hit := _cached_settings(cache, version)) is not None:
        return {"settings": hit}
    busy = HTTPException(409, "settings can be read when the printer isn't printing")
    if _busy(request):
        raise busy
    tmp = request.app.state.settings.data_dir / "tmp" / f"{cache.stem}.gcode"
    async with _lock(request):
        if (hit := _cached_settings(cache, version)) is not None:
            return {"settings": hit}
        if _busy(request):  # a print may have started while this request waited for the lock
            raise busy
        try:
            await _download(request, name, tmp)
            with tmp.open("rb") as f:  # the config block sits in the last few hundred KB
                f.seek(max(0, tmp.stat().st_size - SETTINGS_TAIL))
                text = f.read().decode("utf-8", errors="replace")
        finally:
            tmp.unlink(missing_ok=True)
        found = parse_settings(text)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"version": version, "settings": found}), encoding="utf-8")
    return {"settings": found}


@router.post("/files/upload")
async def upload(request: Request, file: UploadFile = File(...),
                 p: auth.Principal = Depends(auth.require_session)) -> dict:
    s = request.app.state
    name = check_name(file.filename or "")
    if not name.lower().endswith(".gcode"):
        raise HTTPException(400, "only .gcode files can be printed")
    if file.size is not None and file.size > MAX_UPLOAD:
        raise HTTPException(413, "file larger than 512 MB")
    data = await file.read()
    return await upload_bytes(request, name, data, p)


async def upload_bytes(request: Request, name: str, data: bytes, p: auth.Principal) -> dict:
    """Put G-code on the printer under `name` (never starts it) and cache its thumbnail."""
    s = request.app.state
    check_name(name)
    try:  # the printer's upload header carries the name and takes latin-1 only
        name.encode("latin-1")
    except UnicodeEncodeError:
        raise HTTPException(400, "The printer can't take this file name: rename it with plain letters (no – dashes or emoji)")
    if not name.lower().endswith(".gcode"):
        raise HTTPException(400, "only .gcode files can be printed")
    if not data:
        raise HTTPException(400, "file is empty")
    params = {"filename": name, "bytes": len(data)}
    if s.link.state.state in ("printing", "paused"):
        log_action(s.db, "upload", params, p.source, False, error=f"refused: {BUSY}")
        raise HTTPException(409, BUSY)
    try:
        with s.gate.hold:
            result = await asyncio.to_thread(s.http.upload, data, name)
    except PrinterHttpError as e:
        log_action(s.db, "upload", params, p.source, False, error=str(e))
        if e.status == 400:  # the CC2 refuses uploads while printing
            raise HTTPException(409, f"{BUSY} (printer answered HTTP 400)")
        if e.status == 429:
            raise HTTPException(503, "printer busy, try again in a moment")
        raise HTTPException(502, str(e))
    log_action(s.db, "upload", params, p.source, True)
    _settings_path(request, name).unlink(missing_ok=True)
    _save_thumb(request, name, data)
    try:  # for the live layer view; never fails the upload
        await asyncio.to_thread(s.gcode_store.put, name, data)
    except Exception as e:  # noqa: BLE001
        log.warning("could not keep a local copy of %s: %s", name, e)
    return result


@router.delete("/files/{name}")
async def delete(name: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    check_name(name)
    result = await run_gate(request, "delete", {"filename": name}, p)
    _drop_thumb(request, name)
    return {"ok": True, "result": result}


# --- timelapses -----------------------------------------------------------------------------------

async def _timelapses(request: Request) -> list[dict]:
    r = await _printer(request, 1036, {})
    out = []
    for t in r.get("history_task_list") or []:
        url = t.get("time_lapse_video_url") if isinstance(t, dict) else None
        if not isinstance(url, str) or not url:
            continue
        out.append({"name": url.rsplit("/", 1)[-1], "task_name": t.get("task_name"),
                    "begin_time": t.get("begin_time"), "end_time": t.get("end_time"),
                    "size": t.get("time_lapse_video_size"), "status": t.get("time_lapse_video_status"), "duration": t.get("time_lapse_video_duration"),
                    "ready": t.get("time_lapse_video_status") == 2 or (bool(t.get("time_lapse_video_size")) and t.get("time_lapse_video_status") != 1), "_url": url})
    return out


@router.get("/timelapses")
async def timelapses(request: Request, p: auth.Principal = Depends(auth.require_session)) -> list[dict]:
    return [{k: v for k, v in t.items() if k != "_url"} for t in await _timelapses(request)]


@router.post("/timelapses/{name}/render")
async def render_timelapse(name: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Make the video from the printer's recorded frames, so nobody has to press Export on the printer."""
    check_name(name)
    entry = next((t for t in await _timelapses(request) if t["name"] == name), None)
    if entry is None:
        raise HTTPException(404, "no such timelapse")
    if entry["ready"]:
        return {"ok": True, "already": True}
    if not str(entry["_url"]).startswith("picture/"):
        raise HTTPException(409, "this timelapse has no recorded frames to build a video from")
    try:
        await request.app.state.gate.run("render_timelapse", {"url": entry["_url"]}, "app")
    except SafetyError as e:
        raise HTTPException(409, str(e))
    except PrinterError as e:
        raise HTTPException(502, str(e))
    return {"ok": True, "already": False}


@router.get("/timelapses/{name}")
async def timelapse(name: str, request: Request, p: auth.Principal = Depends(auth.require_session)):
    check_name(name)
    entry = next((t for t in await _timelapses(request) if t["name"] == name), None)
    if entry is None:
        raise HTTPException(404, "no such timelapse")
    if not entry["ready"]:
        raise HTTPException(409, "timelapse not ready yet")
    path = request.app.state.settings.data_dir / "timelapses" / name
    async with _lock(request):
        if not path.exists():
            # History keeps entries for videos deleted on the printer's screen, and a missing file makes the
            # printer hang instead of answering 404: probe with a short timeout before the long download.
            if not await asyncio.to_thread(request.app.state.http.exists, entry["_url"]):
                raise HTTPException(404, "this video is no longer on the printer")
            await _download(request, entry["_url"], path)
    # Content-Disposition names the file, so the phone's share sheet / save keeps the name.
    return FileResponse(path, media_type="video/mp4", filename=name)
