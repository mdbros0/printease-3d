"""Settings spec, preset values, saved presets and per-plate saved setups."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from orcaslicer_mcp.orca import OrcaError

from .. import auth
from printhub.db import now_iso

from ..library import filament_edit
from ..library.spools import _check as _spool_check
from ..library.presets import DuplicateName, PlateSetups, Presets
from ..library.settings_spec import preset_values, spec_json

router = APIRouter(prefix="/api")


def _call(fn, *a):
    try:
        return fn(*a)
    except DuplicateName as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/settings/spec")
async def spec(p: auth.Principal = Depends(auth.require_session)) -> dict:
    return spec_json()


@router.get("/settings/preset-values")
async def get_preset_values(process: str, p: auth.Principal = Depends(auth.require_session)) -> dict:
    try:
        return {"process": process, "values": await asyncio.to_thread(preset_values, process)}
    except OrcaError as e:
        raise HTTPException(404, str(e))


@router.get("/settings/presets")
async def list_presets(request: Request, p: auth.Principal = Depends(auth.require_session)) -> list[dict]:
    return Presets(request.app.state.db).list()


@router.post("/settings/presets", status_code=201)
async def create_preset(request: Request, body: dict = Body(...),
                        p: auth.Principal = Depends(auth.require_session)) -> dict:
    return _call(Presets(request.app.state.db).create, body.get("name"), body.get("process"),
                 body.get("overrides") or {})


@router.patch("/settings/presets/{preset_id}")
async def rename_preset(preset_id: int, request: Request, body: dict = Body(...),
                        p: auth.Principal = Depends(auth.require_session)) -> dict:
    r = _call(Presets(request.app.state.db).rename, preset_id, body.get("name"))
    if r is None:
        raise HTTPException(404, "no such preset")
    return r


@router.delete("/settings/presets/{preset_id}")
async def delete_preset(preset_id: int, request: Request,
                        p: auth.Principal = Depends(auth.require_session)) -> dict:
    if not Presets(request.app.state.db).delete(preset_id):
        raise HTTPException(404, "no such preset")
    return {"ok": True}


EXPORT_FORMAT = 3   # 1: presets + filament copies; 2 adds spools and spool history; 3 adds spool prices, cost
# settings, maintenance tasks and the calibration log. Never credentials. Projects aren't included: they point at
# library models, which a backup doesn't carry.


@router.get("/settings/export")
async def export_presets(request: Request, p: auth.Principal = Depends(auth.require_session)) -> JSONResponse:
    """Backup: the saved process presets and the user's own filament copies (never stock OrcaSlicer profiles)."""
    body = {"format": EXPORT_FORMAT, "app": "printhub", "exported": now_iso(),
            "process_presets": [{"name": r["name"], "process": r["process"], "overrides": r["overrides"]}
                                for r in Presets(request.app.state.db).list()],
            "filament_copies": await asyncio.to_thread(filament_edit.export_all),
            "spools": request.app.state.spools.list(include_archived=True),
            "spool_history": _spool_history(request.app.state.db),
            "spool_prices": {str(k): v for k, v in request.app.state.costs.prices().items()},
            "cost_settings": request.app.state.costs.settings(),
            "maintenance": request.app.state.maintenance.export(),
            "calibration_log": request.app.state.calibration.export()}
    return JSONResponse(body, headers={"Content-Disposition": 'attachment; filename="printhub-presets.json"'})


def _spool_history(db) -> list[dict]:
    """Prints that drew filament from a spool: just the deduction record, nothing about the printer."""
    out = []
    for r in db.execute("select printer_filename, started, ended, result, progress, grams_json from prints order by id"):
        try:
            by_spool = (json.loads(r[5]) if r[5] else {}).get("by_spool")
        except ValueError:
            by_spool = None
        if by_spool:
            out.append({"filename": r[0], "started": r[1], "ended": r[2], "result": r[3], "progress": r[4], "by_spool": by_spool})
    return out


def _restore_spools(db, spools: list, history: list) -> tuple[int, int]:
    """Replace the spool list (ids kept, so history still points at the right spool) and re-add missing history."""
    rows = []
    for e in spools:
        if not isinstance(e, dict):
            raise ValueError("a spool entry is not an object")
        try:
            name, material, colour = _spool_check(e.get("name"), e.get("material"), e.get("colour"), e.get("start_g"),
                                                  e.get("remaining_g"), e.get("tray_id"))
            sid = int(e["id"])
            rem = float(e["remaining_g"] if e.get("remaining_g") is not None else e["start_g"])
        except (KeyError, TypeError, ValueError) as ex:
            raise ValueError(f"bad spool entry: {ex}") from None
        rows.append((sid, name, material, colour, float(e["start_g"]), rem, e.get("tray_id"), int(bool(e.get("archived"))),
                     str(e.get("created") or now_iso())))
    if len({r[0] for r in rows}) != len(rows) or len({r[6] for r in rows if r[6] is not None}) != len([r for r in rows if r[6] is not None]):
        raise ValueError("duplicate spool id or tray in the file")
    hist = [h for h in history if isinstance(h, dict) and isinstance(h.get("by_spool"), dict) and h.get("filename") and h.get("started")]
    db.execute("delete from spools")
    for r in rows:
        db.execute("insert into spools (id, name, material, colour, start_g, remaining_g, tray_id, archived, created) "
                   "values (?,?,?,?,?,?,?,?,?)", r)
    added = 0
    for h in hist:
        if db.execute("select 1 from prints where printer_filename=? and started=?", (h["filename"], h["started"])).fetchone():
            continue
        db.execute("insert into prints (printer_filename, started, ended, result, progress, grams_json, deduction) "
                   "values (?,?,?,?,?,?,'done')", (str(h["filename"]), str(h["started"]), h.get("ended"), str(h.get("result") or "completed"),
                                                   h.get("progress"), json.dumps({"by_spool": h["by_spool"]})))
        added += 1
    return len(rows), added


def _import(db, body: dict, state=None) -> dict:
    from orcaslicer_mcp import orca

    if not isinstance(body, dict) or body.get("app") != "printhub" or not isinstance(body.get("format"), int):
        raise ValueError("not a PrintEase 3D presets file")
    if body["format"] > EXPORT_FORMAT:
        raise ValueError("this file is from a newer PrintEase 3D; update the app first")
    presets, fils = Presets(db), filament_edit
    res = {"added": 0, "renamed": 0, "skipped": 0, "problems": [], "spools": 0, "history": 0}
    if body["format"] >= 2 and "spools" in body:   # validated first: a bad file changes nothing
        if not isinstance(body["spools"], list) or not isinstance(body.get("spool_history") or [], list):
            raise ValueError("spools must be a list")
        res["spools"], res["history"] = _restore_spools(db, body["spools"], body.get("spool_history") or [])
    taken = {r["name"] for r in presets.list()}
    for e in body.get("process_presets") or []:
        try:
            if not isinstance(e, dict):
                raise ValueError("entry is not an object")
            name = presets._name(e.get("name"))
            final = fils.unique_name(name, taken)
            presets.create(final, e.get("process"), e.get("overrides") or {})
        except ValueError as ex:
            res["skipped"] += 1
            res["problems"].append(f"{e.get('name') if isinstance(e, dict) else '?'}: {ex}")
            continue
        taken.add(final)
        res["added"] += 1
        res["renamed"] += final != name
    for e in body.get("filament_copies") or []:
        try:
            if not isinstance(e, dict):
                raise ValueError("entry is not an object")
            name = fils._clean_name(e.get("name"))
            taken_f = set(orca._index(orca.profiles_root(orca.find_exe()), "Elegoo", "filament"))
            final = fils.unique_name(name, taken_f)
            fils.create(str(e.get("stock") or ""), final, e.get("values") or {})
        except (ValueError, OrcaError) as ex:  # FilamentError is a ValueError
            res["skipped"] += 1
            res["problems"].append(f"{e.get('name') if isinstance(e, dict) else '?'}: {ex}")
            continue
        res["added"] += 1
        res["renamed"] += final != name
    if state is not None and body["format"] >= 3:
        _restore_v3(state, body, res)
    res["problems"] = res["problems"][:20]
    return res


def _restore_v3(state, body: dict, res: dict) -> None:
    """Spool prices (for spools that exist), cost settings, maintenance tasks and calibration history."""
    have = {s["id"] for s in state.spools.list(include_archived=True)}
    prices = body.get("spool_prices") if isinstance(body.get("spool_prices"), dict) else {}
    for k, v in prices.items():
        try:
            if int(k) in have:
                state.costs.set_price(int(k), float(v))
        except (TypeError, ValueError) as ex:
            res["problems"].append(f"spool price {k}: {ex}")
    if isinstance(body.get("cost_settings"), dict):
        try:
            state.costs.save_settings(body["cost_settings"])
        except ValueError as ex:
            res["problems"].append(f"cost settings: {ex}")
    res["maintenance"], bad = state.maintenance.restore(body.get("maintenance") or [])
    res["problems"].extend(bad)
    res["calibration"] = state.calibration.restore(body.get("calibration_log") or [])


@router.post("/settings/import")
async def import_presets(request: Request, body: dict = Body(...),
                         p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Restore a file from /settings/export. Raw OrcaSlicer/Bambu profiles are refused."""
    r = _call(_import, request.app.state.db, body, request.app.state)
    from .library import _FIL_CACHE

    _FIL_CACHE.clear()
    return r


def _model(request: Request, model_id: str) -> None:
    if request.app.state.library.get(model_id) is None:
        raise HTTPException(404, "no such model")


@router.get("/library/models/{model_id}/plates/{n}/setup")
async def get_setup(model_id: str, n: int, request: Request,
                    p: auth.Principal = Depends(auth.require_session)) -> dict:
    _model(request, model_id)
    r = PlateSetups(request.app.state.db).get(model_id, n)
    if r is None:
        raise HTTPException(404, "no saved setup for this plate")
    return r


@router.put("/library/models/{model_id}/plates/{n}/setup")
async def put_setup(model_id: str, n: int, request: Request, body: dict = Body(...),
                    p: auth.Principal = Depends(auth.require_session)) -> dict:
    _model(request, model_id)
    return _call(PlateSetups(request.app.state.db).put, model_id, n, body)
