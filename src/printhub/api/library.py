"""The model library: upload 3MF/STL, list, open, delete, plate thumbnails, suggested settings, presets."""

from __future__ import annotations

import asyncio
import logging
import json
import re
import shutil
import subprocess
import uuid
import zipfile
from pathlib import Path

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from typing import Literal

from pydantic import BaseModel

from .. import auth, defaults, pickup
from ..browse import REGISTRY
from ..library import filament_edit
from ..library.estimates import seconds as _seconds
from ..library.combine import CombineError, build_combined, has_small_part
from ..library.designer_notes import read_notes
from ..library.joined import find_parts, flat_settings, part_names
from ..library.part_settings import PartPlan, check_edits, dropped_settings
from ..library.presets import PlateSetups, part_choice
from ..library.designer import designer_overrides
from ..setup.app import is_local
from .files import MAX_UPLOAD

router = APIRouter(prefix="/api/library")
log = logging.getLogger(__name__)
_ARRANGE = asyncio.Lock()   # one arrange (an OrcaSlicer process) at a time

BLOCK = 1024 * 1024
VENDOR = "Elegoo"
CC2_QUERY = "@Elegoo CC2 0.4 nozzle"
BAD_TYPE = "only .3mf and .stl go in the library; .gcode goes to the printer"


class Suggested(BaseModel):
    process: str | None = None
    overrides: dict | None = None
    parts: dict[str, dict] | None = None   # settings of single parts, by name or id
    notes: str | None = None


def _copy_limited(src, dest: Path, limit: int) -> bool:
    """Copy in 1 MiB blocks; False (partial file left for the caller to delete) once over `limit`."""
    total = 0
    with dest.open("wb") as out:
        while block := src.read(BLOCK):
            total += len(block)
            if total > limit:
                return False
            out.write(block)
    return True


@router.post("/upload")
async def upload(request: Request, file: UploadFile = File(...), source: str = Form("phone"),
                 model_id: str = Form(""), p: auth.Principal = Depends(auth.require_session)) -> dict:
    s = request.app.state
    name = file.filename or ""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    if not base.lower().endswith((".3mf", ".stl", ".zip")):
        raise HTTPException(400, BAD_TYPE)
    site = REGISTRY.get(source)         # a model the phone downloaded itself from a browse site (Thingiverse blocks the server)
    if source not in ("phone", "claude") and site is None:
        raise HTTPException(400, "source must be phone or claude")
    if site is not None and not re.fullmatch(site.id_pattern, model_id):
        raise HTTPException(400, "model_id is not valid for " + site.name)
    if source == "claude" and p.source != "mcp":
        raise HTTPException(403, "only Claude (the MCP key) can upload as claude")
    if file.size is not None and file.size > MAX_UPLOAD:
        raise HTTPException(413, "file larger than 512 MB")
    tmp_dir = s.settings.data_dir / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / uuid.uuid4().hex
    try:
        if not await asyncio.to_thread(_copy_limited, file.file, tmp, MAX_UPLOAD):
            raise HTTPException(413, "file larger than 512 MB")
        url = site(None).model_url(model_id) if site else None
        return await _add_file(s.library, tmp, base, tmp_dir, source, url)
    finally:
        tmp.unlink(missing_ok=True)  # add() moves or removes it on success


async def _add_file(library, tmp: Path, name: str, tmp_dir: Path, source: str, url: str | None) -> dict:
    if name.lower().endswith(".zip"):
        return await _add_zip(library, tmp, tmp_dir, source, url)
    try:
        model, duplicate = await library.add(tmp, name, source, url)
    except ValueError:
        raise HTTPException(400, BAD_TYPE)
    return {"model": model, "duplicate": duplicate}


class PickupBody(BaseModel):
    source: str
    model_id: str


def _pickup_state(p: pickup.Pickup | None) -> dict:
    return {"watching": bool(p and p.active), "added": p.added if p else [], "skipped": p.skipped if p else []}


@router.get("/pickup")
async def pickup_look(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    """`here`: this browser runs on the PC, so what it downloads can be picked up. While watching, each call also looks."""
    s = request.app.state
    if not is_local(request):
        return {"here": False, **_pickup_state(None)}
    w: pickup.Pickup | None = getattr(s, "pickup", None)
    if w is None:
        return {"here": pickup.downloads_folder() is not None, **_pickup_state(None)}
    tmp_dir = s.settings.data_dir / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    for f in await asyncio.to_thread(w.ready):
        tmp = tmp_dir / uuid.uuid4().hex
        try:
            def copy(f=f, tmp=tmp) -> bool:
                with f.open("rb") as src:
                    return _copy_limited(src, tmp, MAX_UPLOAD)
            if not await asyncio.to_thread(copy):
                raise ValueError("too large")
            r = await _add_file(s.library, tmp, f.name, tmp_dir, w.source, REGISTRY[w.source](None).model_url(w.model_id))
            w.added.append(r["model"]["id"])
        except (OSError, ValueError, HTTPException):
            w.skipped.append(f.name)
        finally:
            tmp.unlink(missing_ok=True)
    return {"here": True, **_pickup_state(w)}


@router.post("/pickup")
async def pickup_start(body: PickupBody, request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    site = REGISTRY.get(body.source)
    if site is None or not re.fullmatch(site.id_pattern, body.model_id):
        raise HTTPException(400, "unknown model")
    folder = pickup.downloads_folder()
    if not is_local(request) or folder is None:
        raise HTTPException(409, "Downloads can only be picked up on the PC that runs PrintEase 3D")
    request.app.state.pickup = w = pickup.Pickup(folder, body.source, body.model_id)
    return {"here": True, **_pickup_state(w)}


@router.delete("/pickup")
async def pickup_stop(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    request.app.state.pickup = None
    return {"here": is_local(request), **_pickup_state(None)}


ZIP_MAX_FILES = 300


def _zip_entries(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """The .stl/.3mf files of a zip (the "download all" archive of a model site); folders, junk and odd paths are skipped."""
    out = []
    for i in zf.infolist():
        name = i.filename.replace("\\", "/")
        if i.is_dir() or "__MACOSX/" in name or name.startswith("/") or ".." in name.split("/"):
            continue
        if name.rsplit("/", 1)[-1].lower().endswith((".stl", ".3mf")) and 0 < i.file_size <= MAX_UPLOAD:
            out.append(i)
    return out


async def _add_zip(library, zip_path: Path, tmp_dir: Path, source: str, url: str | None) -> dict:
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile:
        raise HTTPException(400, "that is not a readable .zip file")
    models, fresh, dup = [], 0, 0
    with zf:
        entries = _zip_entries(zf)
        if not entries:
            raise HTTPException(400, "no .stl or .3mf files in that .zip")
        if len(entries) > ZIP_MAX_FILES:
            raise HTTPException(400, f"more than {ZIP_MAX_FILES} model files in that .zip")
        for i in entries:
            part = tmp_dir / uuid.uuid4().hex
            try:
                def extract(i=i, part=part) -> None:
                    with zf.open(i) as src:
                        if not _copy_limited(src, part, MAX_UPLOAD):
                            raise ValueError("too large")
                try:
                    await asyncio.to_thread(extract)
                    model, duplicate = await library.add(part, i.filename.replace("\\", "/").rsplit("/", 1)[-1], source, url)
                except ValueError:
                    continue
                models.append(model)
                dup += 1 if duplicate else 0
                fresh += 0 if duplicate else 1
            finally:
                part.unlink(missing_ok=True)
    if not models:
        raise HTTPException(400, "none of the files in that .zip could be imported")
    return {"model": models[0], "duplicate": dup == len(models), "added": fresh, "duplicates": dup, "skipped": len(entries) - len(models)}


def _get(request: Request, model_id: str) -> dict:
    m = request.app.state.library.get(model_id)
    if m is None:
        raise HTTPException(404, "no such model")
    return m


@router.get("/models")
async def list_models(request: Request, p: auth.Principal = Depends(auth.require_session)) -> list[dict]:
    return request.app.state.library.list()


@router.get("/models/{model_id}")
async def get_model(model_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    m = _get(request, model_id)
    combined = request.app.state.db.execute("select 1 from combined where model_id=?", (model_id,)).fetchone() is not None
    return {**m, "slices": request.app.state.library.slices_for(model_id), "combined": combined,
            "rebuild": _rebuild(request, model_id)}


@router.get("/models/{model_id}/dropped")
async def model_dropped(model_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Every setting in the designer's file that PrintEase 3D does not use, by name: {"dropped": [{"where", "names"}]}."""
    m = _get(request, model_id)
    return {"dropped": await asyncio.to_thread(dropped_settings, request.app.state.library.source_path(m))}


@router.get("/models/{model_id}/notes")
async def model_notes(model_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """The designer's description from the 3MF (plain text) and hints picked out of it: glue, press-fit, no supports..."""
    m = _get(request, model_id)
    n = await asyncio.to_thread(read_notes, request.app.state.library.source_path(m))
    return n or {"title": "", "designer": "", "text": "", "hints": []}


class DeleteMany(BaseModel):
    ids: list[str]


@router.post("/models/delete")
async def delete_models(body: DeleteMany, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Delete several models with the single-delete logic. A busy model (being read, slice queued or running) is
    skipped with a reason; ids that are already gone are reported as missing, so a repeat is harmless."""
    ids = list(dict.fromkeys(body.ids))
    if len(ids) > 200:
        raise HTTPException(400, "at most 200 models at a time")
    lib = request.app.state.library
    deleted: list[str] = []
    skipped: list[dict] = []
    missing: list[str] = []
    for mid in ids:
        if lib.get(mid) is None:
            missing.append(mid)
            continue
        try:
            lib.delete(mid)
            deleted.append(mid)
        except ValueError as e:
            skipped.append({"id": mid, "reason": str(e)})
    return {"deleted": deleted, "skipped": skipped, "missing": missing}


@router.delete("/models/{model_id}")
async def delete_model(model_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    _get(request, model_id)
    try:
        request.app.state.library.delete(model_id)
    except ValueError:
        raise HTTPException(409, "this model is busy (being read or sliced); try again shortly")
    return {"ok": True}


@router.get("/models/{model_id}/plates/{n}/thumbnail")
async def plate_thumbnail(model_id: str, n: int, request: Request,
                          p: auth.Principal = Depends(auth.require_session)):
    path = await asyncio.to_thread(request.app.state.library.thumbnail, model_id, n)   # an STL's picture is drawn on first use
    if path is None:
        raise HTTPException(404, "no thumbnail for this plate")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/models/{model_id}/plates/{n}/parts")
async def plate_parts(model_id: str, n: int, request: Request,
                      p: auth.Principal = Depends(auth.require_session)):
    _get(request, model_id)
    try:
        path = await request.app.state.library.ensure_parts(model_id, n)
    except Exception as e:  # noqa: BLE001 - an unreadable mesh is reported, not a 500
        raise HTTPException(422, f"cannot build the parts of this plate: {e}")
    if path is None:
        raise HTTPException(404, "no such plate")
    return FileResponse(path, media_type="application/octet-stream",
                        headers={"Cache-Control": "private, max-age=3600"})


async def _marks(request: Request, model_id: str, plate: int | None):
    _get(request, model_id)
    try:
        path = await request.app.state.library.ensure_marks(model_id, plate)
    except Exception as e:  # noqa: BLE001 - an unreadable mesh is reported, not a 500
        raise HTTPException(422, f"cannot read the painted supports: {e}")
    if path is None:
        raise HTTPException(404, "no painted supports here")
    return FileResponse(path, media_type="application/octet-stream", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/models/{model_id}/plates/{n}/marks")
async def plate_marks(model_id: str, n: int, request: Request, p: auth.Principal = Depends(auth.require_session)):
    """The designer's painted supports of a plate, to draw over its parts (404 when it has none)."""
    return await _marks(request, model_id, n)


@router.get("/models/{model_id}/flat/marks")
async def flat_marks(model_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)):
    """The same for the model as one rigid part (see /flat)."""
    return await _marks(request, model_id, None)


class ArrangeBody(BaseModel):
    parts: list[dict]
    use_part_settings: bool = True
    part_settings: dict = {}


def _part_plan(request: Request, model: dict, plate: int) -> PartPlan:
    """What a plate's saved setup (or the model's suggestion) says about the settings of single parts."""
    saved = PlateSetups(request.app.state.db).get(model["id"], plate) or {}
    use, edits = part_choice(saved.get("setup"), model.get("suggested"))
    return PartPlan(use=use, edits=edits)


def _not_kept(lost: list[dict]) -> str:
    """What a new model's parts could not keep, for its notes."""
    return ". Not kept: " + ", ".join(f"{x['where']} ({', '.join(x['names'])})" for x in lost) if lost else ""


@router.post("/models/{model_id}/plates/{n}/arrange")
async def arrange_plate(model_id: str, n: int, body: ArrangeBody, request: Request,
                        p: auth.Principal = Depends(auth.require_session)) -> dict:
    """OrcaSlicer's own arrange for the edited plate: the same parts back, with new positions."""
    from orcaslicer_mcp.orca import OrcaError

    from ..library import edits, shell
    from ..library.parts import plate_parts as list_parts
    from ..library.threemf import ThreeMFError

    lib = request.app.state.library
    model = _get(request, model_id)
    info = lib.info(model)
    if model["status"] != "ready" or info is None:
        raise HTTPException(409, "this model is not ready yet")
    source = lib.source_path(model)

    def go() -> list[dict]:
        # arranging only needs outlines, so it works on the models' lightweight shells (slicing never does)
        light, light_info = shell.light(source, info)
        on_plate, _ = list_parts(light, light_info, n)
        parts = edits.validate_parts(body.parts, {q.id for q in on_plate})
        added = {}
        for key, a in edits.resolve_added(lib, parts).items():
            path, a_info = shell.light(a.source, a.info)
            added[key] = edits.AddedModel(path, a_info, a.name)
        plan = PartPlan(use=body.use_part_settings, edits=check_edits(body.part_settings))
        return edits.arrange_plate(light, light_info, n, parts, added=added, plan=plan)

    try:
        async with _ARRANGE:
            out = await asyncio.to_thread(go)
            return {"parts": out, "unplaced": [p["id"] for p in out if p.get("unplaced")]}
    except ThreeMFError as e:
        raise HTTPException(404 if "no plate" in str(e) else 422, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "arranging took too long; try again or arrange by hand")
    except OrcaError as e:
        raise HTTPException(422, f"could not arrange: {e}")


class SplitBody(BaseModel):
    process: str


@router.post("/models/{model_id}/plates/{n}/split")
async def split_model(model_id: str, n: int, body: SplitBody, request: Request,
                      p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Split into parts: every loose piece of the plate as its own part of a new Library model "<name> – parts"."""
    from ..library.split import SplitError, split_plate

    lib = request.app.state.library
    m = _get(request, model_id)
    info = lib.info(m)
    if m["status"] != "ready" or info is None:
        raise HTTPException(409, "this model is not ready yet")
    if n not in {pl.index for pl in info.plates}:
        raise HTTPException(404, f"{m['name']} has no plate {n}")
    if not body.process.strip():
        raise HTTPException(400, "process must be a non-empty string")
    work = request.app.state.settings.data_dir / "tmp" / f"split-{uuid.uuid4().hex}"
    lost: list[dict] = []
    try:
        async with _ARRANGE:
            r = await asyncio.to_thread(split_plate, lib.source_path(m), info, n, m["name"], body.process, work,
                                        plan=_part_plan(request, m, n), lost=lost)
        model, _dup = await lib.add(r.path, f"{m['name']} – parts.3mf", "phone")
    except SplitError as e:
        raise HTTPException(422, str(e))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    note = f"Split from: {m['name']} plate {n}, {r.pieces} parts"
    if not r.arranged:
        note += ". They don't all fit on one plate: untick some in Manage, then Auto-arrange"
    lib.set_suggested(model["id"], {"process": body.process}, note + _not_kept(lost))
    return {"model": lib.get(model["id"]), "pieces": r.pieces, "arranged": r.arranged}


class CombineItem(BaseModel):
    model_id: str
    plate: int


class CombineBody(BaseModel):
    items: list[CombineItem]
    process: str
    mode: Literal["layers", "object"] = "layers"   # object: one object at a time (print_sequence by object)


def _sources(request: Request, items: list[dict]) -> list[dict]:
    """Each source plate with its latest done slice's time and colour swaps (for "printing them separately")."""
    lib = request.app.state.library
    out = []
    for it in items:
        m = lib.get(it["model_id"])
        mine = [s for s in (lib.slices_for(it["model_id"]) if m else []) if s["plate"] == it["plate"]]
        done = next((s for s in mine if s["status"] == "done"), None)
        stats = (done or {}).get("stats") or {}
        busy = failed = None
        if done is None:   # still slicing (queued or running): its progress, so the phone can show it
            going = next((s for s in mine if s["status"] in ("queued", "running")), None)
            lv = request.app.state.slicer.live(going["id"]) if going else None
            if going:
                busy = {"progress": (lv or {}).get("progress", 0.0), "queue_pos": (lv or {}).get("queue_pos")}
            elif mine and mine[0]["status"] == "failed":   # the latest try failed: say why instead of waiting forever
                failed = re.sub(r"^slice failed \(exit -?\d+\):\s*", "", mine[0].get("error") or "") or "the slice failed"
        out.append({"model_id": it["model_id"], "plate": it["plate"], "name": m["name"] if m else it.get("name", ""),
                    "seconds": _seconds(stats.get("estimated_time")), "tool_changes": stats.get("tool_changes"), "busy": busy,
                    "failed": failed})
    return out


def _uses_supports(request: Request, items) -> bool:
    """True when any ticked plate prints with supports: the designer's settings or the plate's saved setup."""
    setups = PlateSetups(request.app.state.db)
    for m, src, _info, n in items:
        saved = ((setups.get(m["id"], n) or {}).get("setup") or {}).get("overrides") or {}
        on = saved.get("supports", designer_overrides(src).get("supports") if src.suffix.lower() == ".3mf" else False)
        if on:
            return True
    return False


@router.post("/combine")
async def combine(body: CombineBody, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Combine plates: the ticked plates arranged onto one plate of a new Library model "<name> – combined"."""
    return await _combine(request, [(i.model_id, i.plate) for i in body.items], body.process, body.mode)


@router.get("/combining")
async def combining(request: Request, p: auth.Principal = Depends(auth.require_session)) -> list[dict]:
    """The combines running or waiting for their turn, for the slicing queue screen. They run next to a slice."""
    return list(request.app.state.combining.values())


REBUILT = " (rebuilt)"


def _rebuild(request: Request, model_id: str) -> dict | None:
    """The last "Combine again" of this model since PrintEase 3D started, so a phone that left the page finds it again;
    None without one, or when the copy it made has been deleted."""
    r = request.app.state.rebuilds.get(model_id)
    if r and r["model_id"] and request.app.state.library.get(r["model_id"]) is None:
        return None
    return r


@router.post("/models/{model_id}/combined/again")
async def combine_again(model_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Combine the plates of a combined model again, the same way, as a new model next to it (e.g. to get the painted
    supports that older versions left out)."""
    s = request.app.state
    old = _get(request, model_id)
    row = s.db.execute("select sources_json from combined where model_id=?", (model_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "not a combined model")
    if (s.rebuilds.get(model_id) or {}).get("busy"):
        raise HTTPException(409, "already combining this one again")
    sources = json.loads(row[0])
    gone = sorted({x.get("name") or x["model_id"] for x in sources if s.library.get(x["model_id"]) is None})
    if gone:
        raise HTTPException(409, f"{', '.join(gone)} {'is' if len(gone) == 1 else 'are'} no longer in the library")
    sug = old.get("suggested") or {}
    mode = "object" if (sug.get("overrides") or {}).get("print_sequence") == "by object" else "layers"
    result = {"busy": False, "model_id": None, "error": "It was interrupted; try again"}
    s.rebuilds[model_id] = {"busy": True, "model_id": None, "error": None}
    try:
        made = await _combine(request, [(x["model_id"], x["plate"]) for x in sources], sug.get("process") or defaults.balanced(),
                              mode, old["name"].removesuffix(REBUILT) + REBUILT)
        result |= {"model_id": made["model"]["id"], "error": None}
        return made
    except HTTPException as e:
        result["error"] = e.detail
        raise
    finally:
        s.rebuilds[model_id] = result


async def _combine(request: Request, keys: list[tuple[str, int]], process: str, mode: str, name: str | None = None) -> dict:
    lib = request.app.state.library
    if len(keys) < 2 or len(set(keys)) < len(keys):
        raise HTTPException(400, "Tick at least two different plates")
    if not process.strip():
        raise HTTPException(400, "process must be a non-empty string")
    items = []
    for mid, n in keys:
        m = _get(request, mid)
        info = lib.info(m)
        if m["status"] != "ready" or info is None:
            raise HTTPException(409, f"{m['name']} is not ready yet")
        if n not in {pl.index for pl in info.plates}:
            raise HTTPException(404, f"{m['name']} has no plate {n}")
        items.append((m, lib.source_path(m), info, n))
    name = name or f"{items[0][0]['name']} – combined"
    jid = uuid.uuid4().hex
    work = request.app.state.settings.data_dir / "tmp" / f"combine-{jid}"
    plans = {(m["id"], n): _part_plan(request, m, n) for m, _s, _i, n in items}
    lost: list[dict] = []
    jobs = request.app.state.combining
    jobs[jid] = {"id": jid, "name": name, "running": False, "plates": len(items), "model_id": keys[0][0], "plate": keys[0][1]}
    try:
        async with _ARRANGE:
            jobs[jid]["running"] = True
            out = await asyncio.to_thread(build_combined, items, process, work, mode=mode,
                                          supports=await asyncio.to_thread(_uses_supports, request, items),
                                          plans=plans, lost=lost)
        # before the model shows up as ready: a page that opens it then finds its settings too
        small = await asyncio.to_thread(has_small_part, items)
        model, _dup = await lib.add(out, f"{name}.3mf", "phone")
    except CombineError as e:
        raise HTTPException(422, str(e))
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "arranging took too long; try again")
    finally:
        jobs.pop(jid, None)
        shutil.rmtree(work, ignore_errors=True)
    names = ", ".join(f"{m['name']} plate {n}" for m, _s, _i, n in items)
    sug: dict = {"process": process}
    # the designer's own settings (supports, infill...) travel inside the file and show as theirs, as on the original
    over = {"print_sequence": "by object"} if mode == "object" else {}
    if small:
        over |= {"brim_type": "outer_only", "brim_width": 3}
    if over:
        sug["overrides"] = over
    lib.set_suggested(model["id"], sug, f"Combined from: {names}{_not_kept(lost)}")
    plain = [{"model_id": m["id"], "plate": n, "name": m["name"]} for m, _s, _i, n in items]
    request.app.state.db.execute("insert or replace into combined (model_id, sources_json) values (?, ?)",
                                 (model["id"], json.dumps(plain)))
    return {"model": lib.get(model["id"]), "sources": _sources(request, plain)}


def _nearest_slots(info, plate: int, canvas: list) -> dict[int, int]:
    """File colour -> CANVAS tray by nearest colour (loaded trays first); without CANVAS data, colour n -> tray n-1."""
    from ..library.slicing import _distance

    loaded = [s for s in canvas if s.status != 0] or list(canvas)
    out: dict[int, int] = {}
    for c in info.plate(plate).colours or [1]:
        f = next((f for f in info.filaments if f.index == c), None)
        if loaded and f and f.colour:
            out[c] = min(loaded, key=lambda s: _distance(f.colour, s.color or "#000000")).tray_id
        else:
            out[c] = (c - 1) % 4
    return out


@router.post("/models/{model_id}/combined/slice-sources")
async def slice_sources(model_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Queue a slice of every source plate of a combined model that has none yet, with the combined model's process,
    the plate's saved settings over its designer's, and colours matched to the nearest CANVAS slot (for the comparison)."""
    from ..library.slicing import SliceRequest

    s = request.app.state
    row = s.db.execute("select sources_json from combined where model_id=?", (model_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "not a combined model")
    process = ((_get(request, model_id).get("suggested") or {}).get("process")) or ""
    queued = 0
    for src in _sources(request, json.loads(row[0])):
        if src["seconds"] is not None or src["busy"]:   # done, or already slicing
            continue
        m = s.library.get(src["model_id"])
        info = s.library.info(m) if m else None
        if info is None:
            continue
        n = src["plate"]
        saved = ((PlateSetups(s.db).get(m["id"], n) or {}).get("setup")) or {}
        theirs = await asyncio.to_thread(designer_overrides, s.library.source_path(m))
        slots = {int(k): v for k, v in (saved.get("slots") or {}).items()}
        if not set(info.plate(n).colours or [1]) <= set(slots):
            slots = _nearest_slots(info, n, s.slicer.canvas())
        parts = _part_plan(request, m, n)
        body = {"plate": n, "process": saved.get("process") or process or defaults.balanced(),
                "overrides": {**theirs, **(saved.get("overrides") or {})}, "slots": slots,
                # only for the time comparison: let OrcaSlicer leave room between parts (designer layouts made for
                # another slicer can be too tight for its supports, e.g. the BB gun's Striker and Barrel)
                "arrange": True, "keep_support_marks": saved.get("keep_support_marks", True),
                # (a model added to the plate is not part of this slice)
                "use_part_settings": parts.use, "part_settings": {k: v for k, v in parts.edits.items() if not k.startswith("+")}}
        try:
            await asyncio.to_thread(s.slicer.submit, m["id"], SliceRequest.from_json(body))
            queued += 1
        except ValueError as e:
            log.warning("could not queue %s plate %s for the comparison: %s", m["id"], n, e)
    return {"queued": queued}


@router.get("/models/{model_id}/combined")
async def combined_sources(model_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """The plates a combined model was made from, with their latest done slice's time (404 for other models)."""
    row = request.app.state.db.execute("select sources_json from combined where model_id=?", (model_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "not a combined model")
    return {"sources": _sources(request, json.loads(row[0]))}


@router.get("/models/{model_id}/flat")
async def flat_model(model_id: str, request: Request, p: auth.Principal = Depends(auth.require_session)):
    """Display file of the model as ONE rigid part (all its first-plate parts together) for 'add model to this plate'.
    A multicolour model is refused: it cannot be combined yet."""
    from ..library.parts import write_flat_file

    lib = request.app.state.library
    model = _get(request, model_id)
    info = lib.info(model)
    if model["status"] != "ready" or info is None:
        raise HTTPException(409, "this model is not ready yet")
    dest = request.app.state.settings.data_dir / "tmp" / f"flat-{uuid.uuid4().hex}.bin.gz"
    try:
        extra = await asyncio.to_thread(flat_settings, lib.source_path(model), info.plates[0].index)
        part = await asyncio.to_thread(write_flat_file, lib.source_path(model), info, dest, model.get("name"), extra=extra,
                                       support_marks=await asyncio.to_thread(lib.has_support_marks, model_id))
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(422, f"cannot read this model: {e}")
    try:
        data = dest.read_bytes()
    finally:
        dest.unlink(missing_ok=True)
    from fastapi.responses import Response
    return Response(data, media_type="application/octet-stream", headers={"Cache-Control": "private, max-age=3600"})


@router.put("/models/{model_id}/suggested")
async def set_suggested(model_id: str, body: Suggested, request: Request,
                        p: auth.Principal = Depends(auth.require_session)) -> dict:
    lib = request.app.state.library
    model = _get(request, model_id)
    settings = body.model_dump(exclude={"notes", "parts"}, exclude_none=True)
    if body.parts:
        info = lib.info(model)
        if info is None:
            raise HTTPException(409, "this model is not ready yet")
        try:
            settings["parts"] = find_parts(body.parts, await asyncio.to_thread(part_names, lib.source_path(model), info))
        except ValueError as e:
            raise HTTPException(400, str(e))
    if "overrides" in settings:
        from ..library.slicing import SliceRequest

        try:
            SliceRequest.from_json({"overrides": settings["overrides"]})
        except ValueError as e:
            raise HTTPException(400, str(e))
    if "process" in settings and not settings["process"].strip():
        raise HTTPException(400, "process must be a non-empty string")
    return lib.set_suggested(model_id, settings, body.notes)


def _presets() -> list[str]:
    from orcaslicer_mcp import orca

    root = orca.profiles_root(orca.find_exe())
    dirs = [root / VENDOR / "process" / defaults.tag(), orca.user_profile_dir("process")]  # the user's own come first too
    names = sorted({n for d in dirs if d for f in d.glob("*.json") if (n := _name(f))}, key=lambda n: (not n.endswith(defaults.tag()), n))
    for n in orca.list_profiles(root, VENDOR, "process", CC2_QUERY):
        if n not in names:
            names.append(n)
    return names


def _name(f: Path) -> str | None:
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data.get("name") if data.get("instantiation") == "true" else None


_FIL_CACHE: dict = {}


def _filament_profiles() -> list[dict]:
    """Filament profiles that fit the CC2 0.4: name, material, nozzle and textured-PEI bed temperature. Cached."""
    from orcaslicer_mcp import orca
    from ..library.slicing import MACHINE, VENDOR

    root = orca.profiles_root(orca.find_exe())
    if _FIL_CACHE.get("root") == root and _FIL_CACHE.get("mine") == filament_edit.user_names():
        return _FIL_CACHE["items"]
    idx = orca._index(root, VENDOR, "filament")  # read the profile files once, not once per profile
    raw: dict[str, dict] = {}

    def load(n: str) -> dict:
        if n not in raw:
            raw[n] = json.loads(idx[n].read_text(encoding="utf-8"))
        return raw[n]

    def flat(n: str) -> dict:
        chain, seen = [], set()
        while n and n in idx and n not in seen:
            seen.add(n)
            chain.append(load(n))
            n = chain[-1].get("inherits", "")
        out: dict = {}
        for d in reversed(chain):
            out.update(d)
        return out

    def first(r, k):
        v = r.get(k)
        v = v[0] if isinstance(v, list) and v else v
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None

    mine = filament_edit.user_names()
    items = []
    for name in orca.list_profiles(root, VENDOR, "filament"):
        try:
            r = flat(name)
        except Exception:  # noqa: BLE001 - one broken profile must not hide the rest
            continue
        compat = r.get("compatible_printers") or []
        if compat and MACHINE not in compat:
            continue
        ft = r.get("filament_type") or [""]
        items.append({"name": name, "material": ft[0] if isinstance(ft, list) else str(ft), "nozzle": first(r, "nozzle_temperature"),
                      "bed": first(r, "textured_plate_temp"), "bed_smooth": first(r, "hot_plate_temp"),
                      "own": name in mine or not name.startswith(("Elegoo ", "Generic ")), "mine": name in mine})
    items.sort(key=lambda i: (not i["own"], i["material"], i["name"]))
    _FIL_CACHE.update(root=root, items=items, mine=mine)
    return items


@router.get("/filaments")
async def filaments(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Filament profiles to pick from, plus what PrintEase 3D picks by itself for each CANVAS slot."""
    from orcaslicer_mcp.orca import OrcaError
    from ..library.slicing import filament_for

    try:
        items = await asyncio.to_thread(_filament_profiles)
        canvas = list(request.app.state.link.state.canvas)
        auto = {str(s.tray_id): (await asyncio.to_thread(filament_for, s, None))[0] for s in canvas if s.status != 0}
    except OrcaError as e:
        raise HTTPException(503, str(e))
    return {"profiles": items, "auto": auto}


def _fil(fn, *a):
    from orcaslicer_mcp.orca import OrcaError

    try:
        out = fn(*a)
    except filament_edit.Missing as e:
        raise HTTPException(404, str(e))
    except filament_edit.Exists as e:
        raise HTTPException(409, str(e))
    except filament_edit.FilamentError as e:
        raise HTTPException(400, str(e))
    except OrcaError as e:
        raise HTTPException(404 if "not found" in str(e) else 503, str(e))
    _FIL_CACHE.clear()
    return out


@router.get("/filaments/edit")
async def filament_get(name: str, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Editable values of a profile (stock or the user's copy), the field ranges, and the stock values."""
    return await asyncio.to_thread(_fil, filament_edit.get, name)


def _logged(cal, fn, src: str, note, *a) -> dict:
    """Run a create/update and log calibration changes against the values before it."""
    before = _fil(filament_edit.get, src)["values"]
    out = _fil(fn, *a)
    cal.record(out["name"], before, out["values"], str(note or ""))
    return out


@router.post("/filament-copies", status_code=201)
async def filament_create(request: Request, body: dict = Body(...), p: auth.Principal = Depends(auth.require_session)) -> dict:
    base = str(body.get("base") or "")
    return await asyncio.to_thread(_logged, request.app.state.calibration, filament_edit.create, base, body.get("note"),
                                   base, body.get("name"), body.get("values") or {})


@router.put("/filament-copies")
async def filament_update(request: Request, body: dict = Body(...), p: auth.Principal = Depends(auth.require_session)) -> dict:
    name = str(body.get("name") or "")
    return await asyncio.to_thread(_logged, request.app.state.calibration, filament_edit.update, name, body.get("note"),
                                   name, body.get("values") or {})


@router.get("/filaments/calibration")
async def calibration_log(name: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> list[dict]:
    """Dated calibration changes (flow, pressure advance, max volumetric speed, nozzle) of one profile, newest first."""
    return request.app.state.calibration.list(name)


@router.post("/filaments/calibration")
async def calibration_save(request: Request, body: dict = Body(...), p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Save calibration results to the user's copy of a filament (created if missing). Used by the MCP."""
    from ..library.calibration import ARGS

    extra = set(body) - set(ARGS) - {"filament", "note"}
    if extra:
        raise HTTPException(422, f"unknown fields: {', '.join(sorted(extra))}")
    values = {ARGS[k]: body[k] for k in ARGS if body.get(k) is not None}
    return await asyncio.to_thread(_fil, request.app.state.calibration.save, str(body.get("filament") or ""), values,
                                   str(body.get("note") or ""))


@router.post("/filament-copies/reset")
async def filament_reset(request: Request, body: dict = Body(...), p: auth.Principal = Depends(auth.require_session)) -> dict:
    name = str(body.get("name") or "")
    return await asyncio.to_thread(_logged, request.app.state.calibration, filament_edit.reset, name, "Reset to stock", name)


@router.patch("/filament-copies")
async def filament_rename(request: Request, body: dict = Body(...), p: auth.Principal = Depends(auth.require_session)) -> dict:
    name = str(body.get("name") or "")
    out = await asyncio.to_thread(_fil, filament_edit.rename, name, body.get("new_name"))
    request.app.state.calibration.rename(name, out["name"])
    return out


@router.delete("/filament-copies")
async def filament_delete(name: str, request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    await asyncio.to_thread(_fil, filament_edit.delete, name)
    request.app.state.calibration.forget(name)
    return {"ok": True}


@router.get("/presets")
async def presets(p: auth.Principal = Depends(auth.require_session)) -> dict:
    from orcaslicer_mcp.orca import OrcaError

    try:
        names = await asyncio.to_thread(_presets)
    except OrcaError as e:
        raise HTTPException(503, str(e))
    return {"process": names, "default": defaults.balanced()}


def _num(stats: dict, key: str, cast) -> None:
    try:
        stats[key] = cast(stats[key])
    except (KeyError, ValueError, TypeError):
        pass


def _stats(gcode_tmp: Path) -> dict:
    from orcaslicer_mcp import orca

    stats = orca.gcode_stats(gcode_tmp)
    _num(stats, "filament_g", float)
    _num(stats, "layers", int)
    return stats


def _store_gcode(gtmp: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(gtmp, out / "slice.gcode")


@router.post("/import-slice")
async def import_slice(request: Request, model: UploadFile = File(...), gcode: UploadFile = File(...),
                       settings_json: str = Form("{}"),
                       p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Claude's own slice: the model (by sha, source claude) and its G-code land in the library as a done slice."""
    if p.source != "mcp":
        raise HTTPException(403, "only Claude (the MCP key) can import slices")
    s = request.app.state
    base = (model.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    if not base.lower().endswith((".3mf", ".stl")):
        raise HTTPException(400, BAD_TYPE)
    if not (gcode.filename or "").lower().endswith(".gcode"):
        raise HTTPException(400, "the slice must be a .gcode file")
    try:
        settings = json.loads(settings_json or "{}")
    except ValueError:
        raise HTTPException(400, "settings_json is not JSON")
    if not isinstance(settings, dict):
        raise HTTPException(400, "settings_json must be an object")
    tmp_dir = s.settings.data_dir / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    mtmp, gtmp = tmp_dir / uuid.uuid4().hex, tmp_dir / uuid.uuid4().hex
    try:
        for up, dest in ((model, mtmp), (gcode, gtmp)):
            if not await asyncio.to_thread(_copy_limited, up.file, dest, MAX_UPLOAD):
                raise HTTPException(413, "file larger than 512 MB")
        m, duplicate = await s.library.add(mtmp, base, "claude")
        if m["status"] == "failed":
            raise HTTPException(400, f"could not read the model: {m.get('error')}")
        stats = await asyncio.to_thread(_stats, gtmp)
        sl = s.library.create_slice(m["id"], 1, settings)
        out = s.slicer.slice_dir(m["id"], sl["id"])
        try:
            await asyncio.to_thread(_store_gcode, gtmp, out)
            sl = s.library.update_slice(sl["id"], status="done", stats=stats,
                                        tool_trays=settings.get("tool_trays", []))
        except BaseException as e:
            shutil.rmtree(out, ignore_errors=True)
            s.library.update_slice(sl["id"], status="failed", error=str(e) or type(e).__name__)
            raise
    finally:
        mtmp.unlink(missing_ok=True)
        gtmp.unlink(missing_ok=True)
    return {"model": m, "slice": sl, "duplicate": duplicate}
