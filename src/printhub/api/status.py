"""Read-only routes: printer state and the audit log."""

from __future__ import annotations

import sys
from dataclasses import asdict
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder

from orcaslicer_mcp import paths

from .. import auth, update
from ..cc2.http import PrinterHttpError
from ..cc2.state import PrinterState
from ..db import recent_actions

router = APIRouter(prefix="/api")

TEST_BUILD = Path(__file__).parent.parent / "TEST_BUILD"   # put there by packaging/build.ps1 -Test: when it was built
# in the package when installed, in the repository otherwise (pyproject.toml puts it there)
SKILL_DIRS = [Path(__file__).parent.parent / "skill", Path(__file__).parents[3] / "skill" / "cc2-printing"]


def state_json(s: PrinterState) -> dict:
    return jsonable_encoder(asdict(s))


@router.get("/status")
def status(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    # Answers while offline too ({"online": false}); the UI shows that instead of an error.
    return state_json(request.app.state.link.state)


def _online(request: Request) -> None:
    if not request.app.state.link.state.online:
        raise HTTPException(503, "The printer is offline")


@router.get("/printer/raw")
def printer_raw(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """The printer's own full status (sub-status, error codes, CANVAS), from the connection that is open anyway."""
    _online(request)
    return request.app.state.link.raw


@router.get("/printer/info")
def printer_info(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """The printer's system info. Read-only."""
    _online(request)
    try:
        return request.app.state.http.system_info()
    except PrinterHttpError as e:
        raise HTTPException(502, str(e)) from None


@router.get("/actions")
def actions(request: Request, limit: int = Query(50, ge=1, le=500),
            p: auth.Principal = Depends(auth.require_session)) -> list[dict]:
    return recent_actions(request.app.state.db, limit)


def version() -> str:
    from importlib.metadata import PackageNotFoundError
    from importlib.metadata import version as installed

    try:
        return installed("orcaslicer-cli-mcp")
    except PackageNotFoundError:
        return ""


@router.post("/update")
def start_update(request: Request, p: auth.Principal = Depends(auth.require_app)) -> dict:
    """Ask the tray app to install the version it found. Not while the printer or slicer is busy: the app restarts."""
    s = request.app.state
    if update.found(s.settings.data_dir, version()) is None:
        raise HTTPException(409, "There is no newer version")
    if s.link.state.online and s.link.state.state != "idle":
        raise HTTPException(409, "The printer is busy. Update when it is done.")
    if s.db.execute("select 1 from slices where status in ('queued','running') limit 1").fetchone():
        raise HTTPException(409, "A model is being sliced. Update when it is done.")
    from .. import desktop

    if not desktop.ask_update(s.settings.data_dir):
        raise HTTPException(409, "Open PrintEase 3D from its icon next to the clock on the PC, then try again.")
    return {"started": True}


@router.post("/update/check")
def check_update(request: Request, auto: bool = False, p: auth.Principal = Depends(auth.require_app)) -> dict:
    """Look for a newer version now. auto = the app was just opened: only when the last look is old, and never an error."""
    s = request.app.state.settings
    if paths.installed() and (not auto or (s.check_updates and update.due(s.data_dir, update.OPEN_EVERY_S))):
        try:
            with httpx.Client() as c:
                update.check(s.data_dir, version(), c)
        except update.UpdateError as e:
            if not auto:
                raise HTTPException(502, f"{e}.")
    elif not auto:
        raise HTTPException(409, "This copy is not updated from here")
    return {"update": update.found(s.data_dir, version()), "checked": update.checked(s.data_dir)}


def skill_text() -> str:
    """The CC2 skill's two files as one text to paste into any AI; empty when this copy has none."""
    for d in SKILL_DIRS:
        if (d / "SKILL.md").is_file():
            files = [(n, (d / n).read_text(encoding="utf-8").strip()) for n in ("SKILL.md", "my-setup.md") if (d / n).is_file()]
            return ("Use these instructions when I ask about 3D printing. If you can save skills, save them as one called cc2-printing, "
                    "with these files.\n\n" + "\n\n".join(f"===== {n} =====\n{t}" for n, t in files) + "\n")
    return ""


@router.get("/assistant")
def assistant(p: auth.Principal = Depends(auth.require_session)) -> dict:
    """How an AI app on this PC starts the MCP server. Only for the installed copy, where it can't start a print."""
    if not paths.installed():
        return {"command": None, "args": []}
    return {"command": str(Path(sys.executable).with_name("python.exe")), "args": ["-m", "orcaslicer_mcp"],
            "skill": skill_text()}


@router.get("/config")
def config(request: Request, p: auth.Principal = Depends(auth.require_session)) -> dict:
    """Limits the UI clamps its inputs to (the Gate enforces them again)."""
    from ..safety import MAX_JOG_MM

    s = request.app.state.settings
    return {"max_nozzle_c": s.max_nozzle_c, "max_bed_c": s.max_bed_c, "max_jog_mm": MAX_JOG_MM,
            "power": bool(getattr(request.app.state, "ha", None)), "version": version(),
            "update": update.found(s.data_dir, version()),
            "checked": update.checked(s.data_dir), "can_update": paths.installed(),
            "test_build": TEST_BUILD.read_text(encoding="utf-8").strip() if TEST_BUILD.is_file() else None}
