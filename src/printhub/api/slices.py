"""Slice jobs: start, poll, toolpath, delete; and the settings a phone starts from."""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import unicodedata
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from orcaslicer_mcp.orca import OrcaError

from .. import auth
from .. import defaults as preset_names
from ..cc2 import methods
from . import files
from ..library.estimates import seconds as _seconds
from ..library.designer import designer_overrides
from ..library.thumb import render_top_view
from ..library.toolpath import write_toolpath
from ..library.worker import NoSuchModel
from ..library.joined import parts_on
from ..library.part_settings import plate_part_settings
from ..library.presets import PlateSetups, part_choice
from ..library.settings_spec import normalize, preset_values
from ..library.slicing import FALLBACK_COLOUR, SliceRequest
from ..library.store import tool_grams

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


def _slice(request: Request, slice_id: str) -> dict:
    s = request.app.state.library.get_slice(slice_id)
    if s is None:
        raise HTTPException(404, "no such slice")
    return s


@router.post("/library/models/{model_id}/slices", status_code=202)
async def create_slice(model_id: str, request: Request, body: dict = Body(...),
                       p: auth.Principal = Depends(auth.require_session)) -> dict:
    s = request.app.state
    try:
        req = SliceRequest.from_json(body)
        return await asyncio.to_thread(s.slicer.submit, model_id, req)
    except NoSuchModel:
        raise HTTPException(404, "no such model")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/slices/active")
async def active_slices(request: Request, p: auth.Principal = Depends(auth.require_session)) -> list[dict]:
    """The slicing queue: what is running now and what waits, with the model's name and live progress."""
    s = request.app.state
    out = []
    for sid in s.slicer.active():
        row = s.library.get_slice(sid)
        live = s.slicer.live(sid)
        if row is None or live is None:
            continue
        name = s.library.db.execute("select name from models where id=?", (row["model_id"],)).fetchone()
        out.append({"id": sid, "model_id": row["model_id"], "model_name": name[0] if name else "Model", "plate": row["plate"],
                    "status": row["status"], "created": row["created"], "live": live})
    return out


@router.get("/slices/{slice_id}")
async def get_slice(slice_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    return {**_slice(request, slice_id), "live": request.app.state.slicer.live(slice_id)}


@router.post("/slices/{slice_id}/cancel")
async def cancel_slice(slice_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    _slice(request, slice_id)
    return {"cancelled": request.app.state.slicer.cancel(slice_id)}


def _slice_gcode(request: Request, s: dict):
    gcodes = sorted(request.app.state.slicer.slice_dir(s["model_id"], s["id"]).glob("*.gcode"))
    if s["status"] != "done" or not gcodes:
        raise HTTPException(404, "the G-code of this slice is gone; slice it again")
    return gcodes[0]


@router.get("/slices/{slice_id}/toolpath")
async def toolpath(slice_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)):
    """The gzipped binary toolpath (format in library/toolpath.py), built on first use for older slices.
    Served as an opaque file with no Content-Encoding: the app gunzips it itself."""
    s = _slice(request, slice_id)
    gcode = _slice_gcode(request, s)
    path = gcode.parent / "toolpath.bin.gz"
    if not path.is_file():
        try:
            await asyncio.to_thread(write_toolpath, gcode, path)
        except OSError:
            raise HTTPException(500, "could not read the G-code of this slice")
    return FileResponse(path, media_type="application/octet-stream")


@router.get("/slices/{slice_id}/gcode")
async def download_gcode(slice_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)):
    s = _slice(request, slice_id)
    gcode = _slice_gcode(request, s)
    return FileResponse(gcode, media_type="text/plain", filename=s.get("printer_filename") or f"plate_{s['plate']}.gcode")


@router.patch("/slices/{slice_id}")
async def patch_slice(slice_id: str, request: Request, body: dict = Body(...),
                      p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Only the bed-levelling choice can change after slicing; it rides in settings_json."""
    s = _slice(request, slice_id)
    if set(body) != {"bed_level"} or not isinstance(body["bed_level"], bool):
        raise HTTPException(400, "only bed_level (true or false) can be changed")
    settings = {**(s.get("settings") or {}), "bed_level": body["bed_level"]}
    return request.app.state.library.update_slice(slice_id, settings=settings)


@router.delete("/slices/{slice_id}")
async def delete_slice(slice_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    s = _slice(request, slice_id)
    if s["status"] in ("queued", "running"):
        raise HTTPException(409, "this slice is still being made")
    lib = request.app.state.library
    lib.db.execute("delete from slices where id=?", (slice_id,))
    shutil.rmtree(request.app.state.slicer.slice_dir(s["model_id"], slice_id), ignore_errors=True)
    return {"ok": True}


_FIGURE = re.compile(r"\b(figure|figurine|bust|head|statue)s?\b", re.I)


def is_figure(model: dict, designer: dict | None = None) -> bool:
    """A figure, statue or bust: the designer printed it at 0.16 mm or finer, or its name says so (whole words)."""
    try:
        if designer and float(designer.get("layer_height") or 1) <= 0.16 + 1e-9:
            return True
    except (TypeError, ValueError):
        pass
    words = " ".join(str(x) for x in (model.get("name"), (model.get("info") or {}).get("category")) if x)
    return bool(_FIGURE.search(words.replace("_", " ")))


def _defaults(model: dict, plate: int, saved: dict | None = None, designer: dict | None = None) -> dict:
    """Saved plate setup -> model's suggested settings -> Display for figures, else Balanced (spec 5.10.6)."""
    first = preset_names.display() if is_figure(model, designer) else preset_names.balanced()
    sug = model.get("suggested") or {}
    setup = (saved or {}).get("setup")
    sug_overrides: dict = {}
    if sug.get("overrides"):
        try:
            sug_overrides = normalize(sug["overrides"])
        except ValueError:
            log.warning("ignoring invalid suggested settings of model %s", model.get("id"))
            sug = {}
    if setup and (setup.get("process") or setup.get("overrides")):
        process = setup.get("process") or sug.get("process") or first
        extra = setup.get("overrides") or {}
    else:
        process = sug.get("process") or first
        extra = sug_overrides
    try:
        base = preset_values(process)
    except OrcaError:
        process = preset_names.balanced()  # that preset is gone; fall back
        base = preset_values(process)
    overrides = dict(base)
    overrides.update(extra)
    info = model.get("info") or {}
    suggested_newer = bool(saved and sug.get("updated") and sug["updated"] > saved["updated"])
    return {"process": process, "overrides": overrides, "preset_values": base, "setup": setup,
            "suggested_newer": suggested_newer, "designer": info.get("designer") or {}}


@router.get("/library/models/{model_id}/defaults")
async def defaults(model_id: str, request: Request, plate: int = 1,
                   p: auth.Principal = Depends(auth.require_session)) -> dict:
    m = request.app.state.library.get(model_id)
    if m is None:
        raise HTTPException(404, "no such model")
    saved = PlateSetups(request.app.state.db).get(model_id, plate)
    try:
        source = request.app.state.library.source_path(m)
        theirs = await asyncio.to_thread(designer_overrides, source)
        out = await asyncio.to_thread(_defaults, m, plate, saved, theirs)
        out["designer_overrides"] = theirs
        # single parts: what the designer set, and the user's (or suggested) settings on top of it
        ids = {i.split("#")[0] for i in await asyncio.to_thread(parts_on, source, plate)} if source.suffix.lower() == ".3mf" else {"1"}
        mine = lambda edits: {k: v for k, v in edits.items() if k in ids or k.startswith("+")}  # noqa: E731 - those of this plate
        out["parts_own"] = await asyncio.to_thread(plate_part_settings, source, plate)
        use, edits = part_choice((saved or {}).get("setup"), m.get("suggested"))
        out["use_part_settings"], out["part_settings"] = use, mine(edits)
        out["suggested_part_settings"] = mine((m.get("suggested") or {}).get("parts") or {})
        return out
    except OrcaError as e:
        raise HTTPException(503, str(e))


PRINTING_MSG = "The printer is printing, so the slice is saved here. Send it when the print is done."
_BAD_NAME_CHARS = re.compile(r"[/\\\x00-\x1f\x7f]")


def printer_name(model_name: str, plate: int, slice_id: str) -> str:
    """`<model> p<plate> <id6>.gcode`, with anything check_name refuses replaced by '-'. Plain ASCII: the printer's
    upload header (X-File-Name) takes latin-1 only, so dashes become '-', accents are dropped, other letters go."""
    plain = unicodedata.normalize("NFKD", model_name.replace("–", "-").replace("—", "-"))
    plain = re.sub(r" {2,}", " ", plain.encode("ascii", "ignore").decode())
    base = _BAD_NAME_CHARS.sub("-", plain).strip()[:150] or "model"
    if base.startswith("."):
        base = "-" + base[1:]
    return files.check_name(f"{base} p{plate} {slice_id[:6]}.gcode")


def plate_thumbnail_fallback(request: Request, name: str, model_id: str, plate: int, gcode: Path | None = None,
                             colours: list[str] | None = None) -> None:
    """CLI slices carry no thumbnail. The model's plate picture (the 3MF's own, or one drawn from the mesh) stands in
    for it. Without one the slice gets a flat top view in the colours it was sliced with (grey when unknown), and so
    does a multicolour slice whose 3MF has no picture: the drawn one shows no colours. A picture already there stays."""
    png_path, none_path = files._thumb_paths(request, name)
    if png_path.is_file():
        return
    lib = request.app.state.library
    plate_png = lib.thumbnail(model_id, plate)
    coloured = False   # a multicolour slice of a 3MF whose picture was only drawn from the mesh
    if plate_png and len(colours or []) > 1:
        model = lib.get(model_id) or {}
        coloured = model.get("ext") == "3mf" and not any(
            pl["index"] == plate and pl.get("thumbnail") for pl in (model.get("info") or {}).get("plates") or [])
    png = None
    if gcode is not None and (coloured or not plate_png):
        try:
            png = render_top_view(gcode, colours or [FALLBACK_COLOUR])
        except Exception:  # noqa: BLE001 - a picture must never block an upload
            log.warning("could not render the slice thumbnail", exc_info=True)
    if png is None and plate_png:
        png = plate_png.read_bytes()
    if png:
        png_path.parent.mkdir(parents=True, exist_ok=True)
        png_path.write_bytes(png)
        none_path.unlink(missing_ok=True)


OFFLINE_MSG = "The printer is offline. Turn it on and try again, or use Print later: it sends the file at the start time."


async def upload_slice(request, slice_id: str, p: auth.Principal) -> str:
    """Put a finished slice on the printer and return its file name there. Never starts a print.
    `request` only needs `.app` (the scheduler sends with the app itself)."""
    s = _slice(request, slice_id)
    lib = request.app.state.library
    if s["status"] != "done":
        raise HTTPException(409, "this slice is not finished")
    if not request.app.state.link.state.online:
        raise HTTPException(503, OFFLINE_MSG)
    if files._busy(request):
        raise HTTPException(409, PRINTING_MSG)
    model = lib.get(s["model_id"])
    gcodes = sorted(request.app.state.slicer.slice_dir(s["model_id"], slice_id).glob("*.gcode"))
    if model is None or not gcodes:
        raise HTTPException(404, "the G-code of this slice is gone; slice it again")
    name = printer_name(model["name"], s["plate"], slice_id)
    data = await asyncio.to_thread(gcodes[0].read_bytes)
    try:
        await files.upload_bytes(request, name, data, p)
    except HTTPException as e:
        if e.status_code == 409 and e.detail.startswith(files.BUSY):
            raise HTTPException(409, PRINTING_MSG)
        raise
    await asyncio.to_thread(plate_thumbnail_fallback, request, name, s["model_id"], s["plate"], gcodes[0],
                            (s.get("settings") or {}).get("colours"))
    lib.update_slice(slice_id, printer_filename=name)
    return name


def _slot_map(s: dict, tools) -> list[dict]:
    trays = s.get("tool_trays") or []
    return [{"t": t, "canvas_id": 0, "tray_id": tray} for t, tray in enumerate(trays)
            if tray is not None and (not tools or t in tools)]


@router.post("/slices/{slice_id}/send")
async def send_slice(slice_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Upload a finished slice to the printer and return what the start screen needs. Never starts a print."""
    name = await upload_slice(request, slice_id, p)
    s = _slice(request, slice_id)
    return await start_payload(request, name, lambda tools: _slot_map(s, tools))


def _materials(s: dict) -> list[str]:
    """The material of each colour of a slice (index = tool), "" when unknown."""
    from .library import _filament_profiles as profiles
    settings = s.get("settings") or {}
    names = settings.get("filaments") or ([settings["filament"]] if settings.get("filament") else [])
    try:
        known = {f["name"]: f["material"] for f in profiles()}
    except Exception:  # noqa: BLE001 - a label must not block planning a print
        log.warning("could not read the filament profiles", exc_info=True)
        known = {}
    # a slice made through the MCP names the types itself; also the fallback for a deleted profile
    types = [t.strip().strip('"') for t in str((s.get("stats") or {}).get("filament_type") or "").split(";")]
    return [known.get(n) or (types[i] if i < len(types) else "") for i, n in enumerate(names)]


@router.post("/slices/{slice_id}/later")
async def plan_later(slice_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """The start screen for Print later, from the slice alone: nothing is sent until the start time,
    so it works with the printer off."""
    s = _slice(request, slice_id)
    if s["status"] != "done":
        raise HTTPException(409, "this slice is not finished")
    model = request.app.state.library.get(s["model_id"])
    if model is None:
        raise HTTPException(404, "this model is gone")
    stats, colours = s.get("stats") or {}, (s.get("settings") or {}).get("colours") or []
    trays = s.get("tool_trays") or []
    materials = await asyncio.to_thread(_materials, s)
    grams = stats.get("filament_g")
    try:
        grams = round(float(grams), 1) if grams is not None else None
    except (TypeError, ValueError):
        grams = None
    file = {"filename": printer_name(model["name"], s["plate"], slice_id),
            "color_map": [{"t": t, "color": colours[t] if t < len(colours) else "",
                           "name": materials[t] if t < len(materials) else ""} for t in range(len(trays) or 1)],
            "print_time": _seconds(stats.get("estimated_time")), "total_filament_used": grams, "tool_grams": tool_grams(s),
            "thumbnail_url": f"/api/library/models/{s['model_id']}/plates/{s['plate']}/thumbnail"}
    return {"file": file, "slot_map": _slot_map(s, set()), "name": model["name"]}


async def start_payload(request: Request, name: str, slot_map) -> dict:
    """What the start screen needs for a file already on the printer. `slot_map` is called with the
    set of tool numbers the file uses (empty when unknown) and returns the slot map."""
    detail = await files._printer(request, *methods.build("file_detail", filename=name))
    detail = {k: v for k, v in detail.items() if k != "error_code"}
    detail.update(filename=name, thumbnail_url=f"/api/files/{quote(name)}/thumbnail")
    detail.setdefault("color_map", [])
    detail["tool_grams"] = tool_grams(request.app.state.library.slice_by_printer_filename(name))
    tools = {c["t"] for c in detail["color_map"] if isinstance(c, dict) and "t" in c}
    return {"file": detail, "slot_map": slot_map(tools)}
