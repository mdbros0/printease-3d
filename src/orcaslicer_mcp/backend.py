"""Use the PrintEase 3D backend (one shared printer connection, audit log, Gate) when it runs.

The MCP authenticates with data/mcp.key, which PrintEase 3D creates; with the key the backend
lets it read and upload, never start, heat or move. When the backend is not running (or
the key is wrong), the tools talk to the printer directly as before.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx
from mcp.server.mcpserver.exceptions import ToolError

from .paths import data_dir

BASE = "http://127.0.0.1:8484"
KEY_FILE = data_dir() / "mcp.key"
PROBE_TIMEOUT = 1.0
CACHE_S = 30.0

_transport: httpx.BaseTransport | None = None  # tests inject an httpx.MockTransport

_cache: dict = {"at": None, "ok": False}


class BackendRefused(ToolError):  # ToolError: the MCP client sees the message
    """The backend answered with an error (a decision, not an outage): report it, do not go around it."""


def reset() -> None:
    _cache.update(at=None, ok=False)


def _key() -> str | None:
    try:
        k = KEY_FILE.read_text().strip()
    except OSError:
        return None
    return k or None


def _headers() -> dict:
    return {"Authorization": f"Bearer {_key()}"}


def available() -> bool:
    now = time.monotonic()
    if _cache["at"] is not None and now - _cache["at"] < CACHE_S:
        return _cache["ok"]
    ok = False
    if _key():
        try:
            ok = httpx.get(f"{BASE}/api/status", headers=_headers(), timeout=PROBE_TIMEOUT).status_code == 200
        except httpx.HTTPError:
            ok = False
    _cache.update(at=now, ok=ok)
    return ok


def _check(r: httpx.Response):
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail", r.text)
        except ValueError:
            detail = r.text
        raise BackendRefused(f"PrintEase 3D: {detail}")
    return r.json()


def get(path: str, timeout: float = 15.0):
    try:
        return _check(httpx.get(f"{BASE}{path}", headers=_headers(), timeout=timeout))
    except httpx.TransportError:
        reset()
        raise


def upload(path: Path, timeout: float = 300.0) -> dict:
    data = Path(path).read_bytes()
    try:
        r = httpx.post(f"{BASE}/api/files/upload", headers=_headers(), timeout=timeout,
                       files={"file": (Path(path).name, data, "application/octet-stream")})
    except httpx.TransportError:
        reset()
        raise
    return _check(r)


def status() -> dict:
    s = get("/api/status")
    return {"state": s.get("state"), "progress": s.get("progress"), "file": s.get("filename") or "",
            "layer": s.get("layer"), "remaining_s": s.get("remaining_s"), "nozzle_c": s.get("nozzle_c"),
            "bed_c": s.get("bed_c"), "filament_detected": bool(s.get("filament_detected"))}


def raw_status() -> dict:
    """The printer's own full status, as the app last heard it."""
    return get("/api/printer/raw")


def printer_info() -> dict:
    return get("/api/printer/info", timeout=30.0)


def list_files() -> list[dict]:
    return [{"filename": f["filename"], "size": f.get("size"), "print_time_s": f.get("print_time")}
            for f in get("/api/files")]


def _call(method: str, path: str, timeout: float = 30.0, **kw):
    try:
        with httpx.Client(transport=_transport, timeout=timeout) as c:
            r = c.request(method, f"{BASE}{path}", headers=_headers(), **kw)
    except httpx.TransportError:
        reset()
        raise
    return _check(r)


def add_model(path: Path, name: str = "", notes: str = "") -> dict:
    """Put a 3MF/STL in the library (source claude); name/notes are applied after the upload."""
    path = Path(path)
    if name and not Path(name).suffix:
        name += path.suffix
    res = _call("POST", "/api/library/upload", timeout=300.0, data={"source": "claude"},
                files={"file": (name or path.name, path.read_bytes(), "application/octet-stream")})
    if notes:
        res["model"] = set_suggested(res["model"]["id"], res["model"].get("suggested") or {}, notes)
    return res


def set_suggested(model_id: str, settings: dict, notes: str | None = None) -> dict:
    body = dict(settings)
    if notes is not None:
        body["notes"] = notes
    return _call("PUT", f"/api/library/models/{model_id}/suggested", json=body)


def list_models() -> list[dict]:
    return _call("GET", "/api/library/models")


def send_slice(slice_id: str) -> dict:
    """PrintEase 3D's own send: upload, thumbnail, kept copy and the slice <-> printer file link. Never starts a print."""
    return _call("POST", f"/api/slices/{slice_id}/send", timeout=300.0)


def save_calibration(body: dict) -> dict:
    """Write calibration results to the user's copy of a filament; PrintEase 3D logs each change."""
    return _call("POST", "/api/library/filaments/calibration", json=body)


def register_slice(model_path: Path, gcode_path: Path, settings: dict) -> dict:
    model_path, gcode_path = Path(model_path), Path(gcode_path)
    return _call("POST", "/api/library/import-slice", timeout=300.0,
                 data={"settings_json": json.dumps(settings)},
                 files={"model": (model_path.name, model_path.read_bytes(), "application/octet-stream"),
                        "gcode": (gcode_path.name, gcode_path.read_bytes(), "application/octet-stream")})
