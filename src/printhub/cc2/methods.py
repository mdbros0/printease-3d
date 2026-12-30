"""CC2 MQTT method numbers and parameter builders: the only place protocol facts from
Phase 0 (docs/cc2-protocol.md) live. Each builder validates its input and returns
(method, params). Safety policy (caps, idle checks) is the Gate's job, not this module's."""

from __future__ import annotations

import re
from typing import Callable

SETTABLE_FANS = ("fan", "aux_fan", "box_fan")  # part, auxiliary, chamber exhaust; PWM 0-255
AXES = ("x", "y", "z")
TRAYS = range(4)  # tray_id 0-3 = CANVAS slots 1-4
SPEED_MODES = range(4)  # silent, balanced, sport, ludicrous


def _status(): return 1002, {}
def _attributes(): return 1001, {}
def _canvas_status(): return 2005, {}
def _history(): return 1036, {}
def _files(): return 1044, {"storage_media": "local", "offset": 0, "limit": 200}
def _file_detail(filename: str): return 1046, {"storage_media": "local", "filename": filename}
def _disk(): return 1048, {"storage_media": "local"}
def _camera(): return 1042, {"enable": True}
def _pause(): return 1021, {}
def _resume(): return 1023, {}
def _stop(): return 1022, {}
def _home(axes: str = "xyz"):
    if not axes or set(axes) - set(AXES):
        raise ValueError(f"home axes must be a subset of xyz, got {axes!r}")
    return 1026, {"homed_axes": axes}


def _light(on: bool): return 1029, {"power": 1 if on else 0}


def _fan(name: str, percent: float):
    if name not in SETTABLE_FANS:
        raise ValueError(f"fan must be one of {SETTABLE_FANS}, got {name!r}")
    if not 0 <= percent <= 100:
        raise ValueError(f"fan percent must be 0-100, got {percent}")
    return 1030, {name: round(percent * 255 / 100)}


def _speed(mode: int):
    if mode not in SPEED_MODES:
        raise ValueError(f"speed mode must be 0-3, got {mode}")
    return 1031, {"mode": mode}


def _temps(nozzle: float | None = None, bed: float | None = None):
    params = {}
    if nozzle is not None:
        params["extruder"] = nozzle
    if bed is not None:
        params["heater_bed"] = bed
    if not params:
        raise ValueError("temps needs nozzle and/or bed")
    return 1028, params


def _jog(axis: str, mm: float):
    if axis not in AXES:
        raise ValueError(f"jog axis must be x, y or z, got {axis!r}")
    return 1027, {"axes": axis, "distance": mm}


def _tray(tray: int) -> dict:
    if tray not in TRAYS:
        raise ValueError(f"tray must be 0-3, got {tray}")
    return {"canvas_id": 0, "tray_id": tray}


def _load(tray: int): return 2001, _tray(tray)
def _unload(tray: int): return 2002, _tray(tray)
def _auto_refill(on: bool): return 2004, {"auto_refill": bool(on)}
PICTURE_URL = re.compile(r"picture/[^/\\\x00-\x1f]{1,255}")


def _render_timelapse(url: str):
    """Build the MP4 from the raw frames of a recorded print (no Export press on the printer). Only the `picture/<name><ts>`
    form from 1036 is valid: the firmware appends .mp4 itself. The reply is an acknowledgement only (docs/cc2-protocol.md)."""
    if not isinstance(url, str) or not PICTURE_URL.fullmatch(url) or ".." in url:
        raise ValueError(f"timelapse url must be the picture/<name> form from the history list, got {url!r}")
    return 1051, {"url": url}


def _delete(filename: str): return 1047, {"storage_media": "local", "file_path": [filename]}


def _start(filename: str, slot_map: list[dict], timelapse: bool = False, bed_level: bool = True):
    # printer_check is the levelling switch (ElegooSlicer sends it every job; per the elegoo-homeassistant docs, leaving
    # it out lets the printer level anyway). UNVERIFIED on this printer: see docs/cc2-protocol.md.
    return 1020, {"storage_media": "local", "filename": filename,
                  "config": {"delay_video": bool(timelapse), "printer_check": bool(bed_level),
                             "print_layout": "A", "bedlevel_force": bool(bed_level),
                             "slot_map": slot_map}}


BUILDERS: dict[str, Callable[..., tuple[int, dict]]] = {
    "status": _status, "attributes": _attributes, "canvas_status": _canvas_status,
    "history": _history, "files": _files, "file_detail": _file_detail, "disk": _disk,
    "camera": _camera, "pause": _pause, "resume": _resume, "stop": _stop, "home": _home,
    "light": _light, "fan": _fan, "speed": _speed, "temps": _temps, "jog": _jog,
    "load": _load, "unload": _unload, "auto_refill": _auto_refill, "delete": _delete,
    "start": _start, "render_timelapse": _render_timelapse,
}

# Replies to these arrive only when the motion finishes (pause 4 s, resume 18 s, stop 9 s,
# load 33 s, unload 51 s; load/unload may first heat a cold nozzle). Others: 10 s.
TIMEOUTS = {1020: 90.0, 1021: 90.0, 1022: 90.0, 1023: 90.0, 2001: 120.0, 2002: 120.0}


def build(method: str, /, **kw) -> tuple[int, dict]:
    try:
        fn = BUILDERS[method]
    except KeyError:
        raise ValueError(f"unknown method {method!r}") from None
    try:
        return fn(**kw)
    except TypeError as e:
        raise ValueError(f"bad parameters for {method}: {e}") from None
