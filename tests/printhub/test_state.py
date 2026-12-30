"""State model tests, replaying captures recorded from the real CC2 (firmware 02.01.01.13)."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from printhub.cc2 import methods
from printhub.cc2.state import PrinterState, Slot, StatusTracker, deep_merge, parse_status

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "cc2"
TZ = datetime.now().astimezone().tzinfo


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def replay(name: str, until: str | None = None) -> tuple[StatusTracker, datetime]:
    """Seed from the probe's FIRST full 1002 and 2005 replies, then apply only 6000 pushes.
    Later full 1002 polls in the capture are ignored, so this proves the deltas alone keep
    the state right."""
    lines = [json.loads(x) for x in (FIX / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]
    own = next(x["topic"].split("/")[2] for x in lines
               if x["topic"].endswith("/register_response")).removesuffix("_req")
    t = StatusTracker()
    seeded_full = seeded_canvas = False
    now = None
    for x in lines:
        if until and x["t"] > until:
            break
        p, now = x["payload"], ts(x["t"])
        if not isinstance(p, dict) or x["dir"] != "in":
            continue
        m = p.get("method")
        if x["topic"].endswith(f"/{own}/api_response") and "result" in p:
            if m == 1002 and not seeded_full:
                t.full(p["result"]); seeded_full = True
            elif m == 2005 and not seeded_canvas:
                t.canvas(p["result"]); seeded_canvas = True
        elif x["topic"].endswith("/api_status") and m == 6000:
            t.delta(p["result"])
    return t, now


# --- deep_merge ---------------------------------------------------------------------------

def test_deep_merge_nested_and_returns_new_dict():
    base = {"a": {"b": 1, "c": 2}, "l": [1, 2]}
    out = deep_merge(base, {"a": {"c": 3}, "l": [9], "n": 1})
    assert out == {"a": {"b": 1, "c": 3}, "l": [9], "n": 1}
    assert base == {"a": {"b": 1, "c": 2}, "l": [1, 2]}  # untouched


# --- replay: idle --------------------------------------------------------------------------

def test_idle_capture():
    t, now = replay("idle-read")
    s = t.state(now)
    assert s.online and s.state == "idle" and s.sub_state == 0
    assert (s.nozzle_target, s.bed_c, s.bed_target, s.chamber_c) == (0, 20, 0, 21)
    assert s.nozzle_c in (21, 22)  # flickers 21<->22 in the pushes
    assert s.light_on is True and s.speed_mode == 1
    assert s.fans == {"fan": 0, "aux_fan": 0, "box_fan": 0, "heater_fan": 0, "controller_fan": 0}
    assert s.filename is None and s.finish_at is None and s.thumbnail_url is None
    assert [(c.tray_id, c.color, c.material) for c in s.canvas] == [
        (0, "#FFFFFF", "PLA"), (1, "#000000", "PLA"), (2, "#F72221", "PLA"), (3, "#898989", "PLA")]
    assert all(c.canvas_id == 0 and c.status == 1 for c in s.canvas)


# --- replay: the test print ----------------------------------------------------------------

P = "print-start-pause-resume-stop"


def test_print_capture_printing():
    s = replay(P, until="2026-12-06T16:51:40")[0].state(ts("2026-12-06T16:51:40"))
    assert s.state == "printing" and s.sub_state == 2075
    assert s.filename == "bed_scraper_strong.gcode"
    assert (s.nozzle_target, s.bed_target) == (220, 60)
    assert s.thumbnail_url == "/api/files/bed_scraper_strong.gcode/thumbnail"
    assert s.active_tray == (0, 3)  # slot_map t0 -> tray 3 (grey)


def test_print_capture_sport_mode():
    s = replay(P, until="2026-12-06T16:53:40")[0].state(ts("2026-12-06T16:53:40"))
    assert s.speed_mode == 2


def test_print_capture_paused():
    s = replay(P, until="2026-12-06T16:55:16")[0].state(ts("2026-12-06T16:55:16"))
    assert s.state == "paused" and s.sub_state == 2502


def test_print_capture_idle_after_stop():
    t, now = replay(P)
    s = t.state(now)
    assert s.state == "idle" and s.sub_state == 0
    assert (s.nozzle_target, s.bed_target) == (0, 0)
    assert s.filename is None


def test_finish_at_local_time():
    now = datetime(2026, 12, 6, 16, 53, 26, tzinfo=TZ)
    raw = {"machine_status": {"status": 2, "sub_status": 2075, "progress": 20},
           "print_status": {"state": "printing", "filename": "x.gcode", "remaining_time_sec": 480}}
    s = parse_status(raw, now)
    assert s.finish_at == now + timedelta(seconds=480)
    assert s.finish_at.tzinfo is not None
    assert parse_status({**raw, "machine_status": {"status": 1}}, now).finish_at is None


# --- robustness ----------------------------------------------------------------------------

def test_delta_before_full_is_ignored():
    t = StatusTracker()
    assert t.delta({"extruder": {"temperature": 50}}) is False
    assert t.state(datetime.now(TZ)).online is False
    t.full({"machine_status": {"status": 1}, "extruder": {"temperature": 20, "target": 0}})
    assert t.delta({"extruder": {"temperature": 25}}) is True
    assert t.state(datetime.now(TZ)).nozzle_c == 25


def test_unknown_keys_tolerated():
    raw = {"machine_status": {"status": 99, "new_field": [1]}, "brand_new_section": {"x": 1},
           "fans": {"mystery_fan": {"speed": 127.5}}, "extruder": "not-a-dict"}
    s = parse_status(raw, datetime.now(TZ))
    assert s.online and s.state == "status 99"
    assert s.fans == {"mystery_fan": 50}
    assert s.nozzle_c is None


def test_key_variants():
    now = datetime.now(TZ)
    a = parse_status({"machine_status": {"status": 1}, "gcode_move": {"speed_mode": 3},
                      "ztemperature_sensor": {"temperature": 30}}, now)
    b = parse_status({"machine_status": {"status": 1}, "gcode_move_inf": {"speed_mode": 3},
                      "chamber": {"temperature": 30}}, now)
    assert (a.speed_mode, a.chamber_c) == (b.speed_mode, b.chamber_c) == (3, 30)


def test_total_layers_from_status_when_present():
    s = parse_status({"machine_status": {"status": 2},
                      "print_status": {"state": "printing", "filename": "f", "total_layer": 25,
                                       "current_layer": 3}}, datetime.now(TZ))
    assert (s.layer, s.total_layers) == (3, 25)


def test_offline_state():
    s = PrinterState.offline()
    assert s.online is False and s.state == "offline" and s.canvas == []


def test_states_are_frozen():
    with pytest.raises(Exception):
        PrinterState.offline().state = "x"  # type: ignore[misc]


# --- methods.build -------------------------------------------------------------------------

def test_build_known_methods():
    assert methods.build("status") == (1002, {})
    assert methods.build("light", on=True) == (1029, {"power": 1})
    assert methods.build("light", on=False) == (1029, {"power": 0})
    assert methods.build("fan", name="fan", percent=100) == (1030, {"fan": 255})
    assert methods.build("fan", name="box_fan", percent=50) == (1030, {"box_fan": 128})
    assert methods.build("speed", mode=2) == (1031, {"mode": 2})
    assert methods.build("temps", nozzle=200) == (1028, {"extruder": 200})
    assert methods.build("temps", nozzle=0, bed=0) == (1028, {"extruder": 0, "heater_bed": 0})
    assert methods.build("home") == (1026, {"homed_axes": "xyz"})
    assert methods.build("jog", axis="y", mm=-10) == (1027, {"axes": "y", "distance": -10})
    assert methods.build("pause") == (1021, {})
    assert methods.build("resume") == (1023, {})
    assert methods.build("stop") == (1022, {})
    assert methods.build("delete", filename="a.gcode") == (1047, {"storage_media": "local", "file_path": ["a.gcode"]})
    assert methods.build("load", tray=3) == (2001, {"canvas_id": 0, "tray_id": 3})
    assert methods.build("unload", tray=3) == (2002, {"canvas_id": 0, "tray_id": 3})
    assert methods.build("camera") == (1042, {"enable": True})
    assert methods.build("start", filename="a.gcode", slot_map=[{"t": 0, "canvas_id": 0, "tray_id": 3}],
                         timelapse=True, bed_level=False) == (1020, {
        "storage_media": "local", "filename": "a.gcode",
        "config": {"delay_video": True, "printer_check": False, "print_layout": "A",
                   "bedlevel_force": False, "slot_map": [{"t": 0, "canvas_id": 0, "tray_id": 3}]}})


@pytest.mark.parametrize("name,kw", [
    ("fan", {"name": "fan", "percent": 101}), ("fan", {"name": "heater_fan", "percent": 50}),
    ("speed", {"mode": 4}), ("jog", {"axis": "e", "mm": 1}), ("load", {"tray": 4}),
    ("temps", {}), ("nope", {}),
])
def test_build_rejects_bad_params(name, kw):
    with pytest.raises(ValueError):
        methods.build(name, **kw)


def test_homed_axes_and_variant():
    now = datetime.now(TZ)
    assert parse_status({"machine_status": {"status": 1}, "tool_head": {"homed_axes": "xyz"}}, now).homed_axes == "xyz"
    assert parse_status({"machine_status": {"status": 1}, "toolhead": {"homed_axes": "xy"}}, now).homed_axes == "xy"
    assert parse_status({"machine_status": {"status": 1}}, now).homed_axes == ""


def test_wrong_types_never_raise():
    raw = {"machine_status": {"status": 2}, "print_status": {"state": "printing", "filename": 123,
                                                              "remaining_time_sec": "soon"},
           "canvas_info": {"canvas_list": None, "active_tray_id": "x"},
           "fans": None, "led": [], "tool_head": None}
    s = parse_status(raw, datetime.now(TZ))
    assert s.online and s.filename is None and s.thumbnail_url is None and s.canvas == []
    raw2 = {"machine_status": {"status": 1}, "canvas_info": {"canvas_list": [{"tray_list": None}, "junk"]}}
    assert parse_status(raw2, datetime.now(TZ)).canvas == []


def test_filament_detected_from_extruder():
    now = datetime.now(TZ)
    assert parse_status({"machine_status": {"status": 1}, "extruder": {"filament_detected": 1}}, now).filament_detected is True
    assert parse_status({"machine_status": {"status": 1}, "extruder": {"filament_detected": 0}}, now).filament_detected is False
    assert parse_status({"machine_status": {"status": 1}}, now).filament_detected is None


def test_state_reads_extruder_mm():
    now = datetime(2026, 1, 1)
    s = parse_status({"machine_status": {"status": 1}, "gcode_move": {"extruder": 1234.5}}, now)
    assert s.extruder_mm == 1234.5
    assert parse_status({"machine_status": {"status": 1}}, now).extruder_mm is None
