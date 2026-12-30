import asyncio
from dataclasses import replace

import pytest

from printhub.cc2.link import PrinterError
from printhub.cc2.state import PrinterState, Slot
from printhub.config import Settings
from printhub.db import open_db, recent_actions
from printhub.safety import Gate, SafetyError

SLOTS = [Slot(0, i, "PLA", "PLA", c, 1) for i, c in enumerate(["#FFFFFF", "#000000", "#F72221", "#898989"])]
IDLE = PrinterState(online=True, state="idle", sub_state=0, canvas=SLOTS, homed_axes="xyz")
PRINTING = replace(IDLE, state="printing", sub_state=2075, filename="a.gcode")
PAUSED = replace(PRINTING, state="paused", sub_state=2502)
DETAIL = {"error_code": 0, "filename": "a.gcode", "color_map": [{"t": 0, "color": "#808080", "name": "PLA"},
                                                                  {"t": 1, "color": "#000000", "name": "PLA"}]}


class FakeLink:
    def __init__(self, state=IDLE):
        self.state = state
        self.sent: list[tuple[int, dict]] = []
        self.on_request = None  # hook: called before replying
        self.fail: PrinterError | None = None

    async def request(self, method, params, timeout=None):
        if self.on_request:
            self.on_request(method)
        if method == 1046:
            return DETAIL
        if self.fail:
            raise self.fail
        self.sent.append((method, params))
        return {"error_code": 0}


@pytest.fixture
def env(tmp_path):
    link, db = FakeLink(), open_db(tmp_path / "db")
    return link, db, Gate(link, db, Settings(token="t"))


def run(coro):
    return asyncio.run(coro)


def rows(db):
    return recent_actions(db, 100)


# --- motion and filament ---------------------------------------------------------------------

@pytest.mark.parametrize("state", [PRINTING, PAUSED])
@pytest.mark.parametrize("action,params", [
    ("jog", {"axis": "z", "mm": 10}), ("home", {}), ("load", {"tray": 3}), ("unload", {"tray": 3})])
def test_motion_and_filament_refused_while_printing_or_paused(env, state, action, params):
    link, db, gate = env
    link.state = state
    with pytest.raises(SafetyError, match="idle"):
        run(gate.run(action, params, "app"))
    assert link.sent == []


def test_jog_needs_homed_axes_and_step_limit(env):
    link, db, gate = env
    link.state = replace(IDLE, homed_axes="")
    with pytest.raises(SafetyError, match="home"):
        run(gate.run("jog", {"axis": "x", "mm": 1}, "app"))
    link.state = IDLE
    with pytest.raises(SafetyError, match="50"):
        run(gate.run("jog", {"axis": "x", "mm": 51}, "app"))
    run(gate.run("jog", {"axis": "x", "mm": -50}, "app"))
    assert link.sent == [(1027, {"axes": "x", "distance": -50})]


def test_jog_needs_only_its_own_axis_homed(env):
    # after homing just X/Y (no nozzle preheat), X and Y may move but Z may not
    link, db, gate = env
    link.state = replace(IDLE, homed_axes="xy")
    run(gate.run("jog", {"axis": "y", "mm": 10}, "app"))
    with pytest.raises(SafetyError, match="home Z"):
        run(gate.run("jog", {"axis": "z", "mm": 1}, "app"))
    assert link.sent == [(1027, {"axes": "y", "distance": 10})]


def test_home_single_axes(env):
    link, db, gate = env
    run(gate.run("home", {"axes": "xy"}, "app"))
    run(gate.run("home", {"axes": "z"}, "app", request_id="r2"))
    assert link.sent == [(1026, {"homed_axes": "xy"}), (1026, {"homed_axes": "z"})]


def test_idle_motion_allowed(env):
    link, db, gate = env
    run(gate.run("home", {}, "app"))
    run(gate.run("load", {"tray": 3}, "app"))
    assert [m for m, _ in link.sent] == [1026, 2001]


# --- temperatures -----------------------------------------------------------------------------

def test_temperature_caps(env):
    link, db, gate = env
    for p in ({"nozzle": 301}, {"bed": 111}, {"nozzle": -1}):
        with pytest.raises(SafetyError):
            run(gate.run("temps", p, "app"))
    run(gate.run("temps", {"nozzle": 300, "bed": 110}, "app"))
    assert link.sent == [(1028, {"extruder": 300, "heater_bed": 110})]


def test_lowered_caps_from_settings(tmp_path):
    link, db = FakeLink(), open_db(tmp_path / "db")
    gate = Gate(link, db, Settings(token="t", max_nozzle_c=250))
    with pytest.raises(SafetyError, match="250"):
        run(gate.run("temps", {"nozzle": 260}, "app"))


# --- source = mcp -------------------------------------------------------------------------------

@pytest.mark.parametrize("action,params", [
    ("start", {"filename": "a.gcode", "slot_map": []}), ("temps", {"nozzle": 0}), ("home", {}),
    ("jog", {"axis": "z", "mm": 1}), ("load", {"tray": 0}), ("unload", {"tray": 0})])
def test_mcp_may_not_start_heat_or_move(env, action, params):
    link, db, gate = env
    with pytest.raises(SafetyError, match="app"):
        run(gate.run(action, params, "mcp"))
    assert link.sent == []


def test_mcp_may_read_and_toggle_light(env):
    link, db, gate = env
    run(gate.run("light", {"on": False}, "mcp"))
    assert link.sent == [(1029, {"power": 0})]


# --- start ----------------------------------------------------------------------------------------

SLOT_MAP = [{"t": 0, "canvas_id": 0, "tray_id": 3}, {"t": 1, "canvas_id": 0, "tray_id": 1}]


def test_start_builds_1020(env):
    link, db, gate = env
    run(gate.run("start", {"filename": "a.gcode", "slot_map": SLOT_MAP, "timelapse": True,
                           "bed_level": False}, "app"))
    assert link.sent == [(1020, {"storage_media": "local", "filename": "a.gcode", "config": {
        "delay_video": True, "printer_check": False, "print_layout": "A", "bedlevel_force": False,
        "slot_map": SLOT_MAP}})]


def test_start_refused_when_not_idle(env):
    link, db, gate = env
    link.state = PRINTING
    with pytest.raises(SafetyError, match="idle"):
        run(gate.run("start", {"filename": "a.gcode", "slot_map": SLOT_MAP}, "app"))


def test_start_rechecks_idle_at_send_time(env):
    link, db, gate = env

    def flip(method):  # someone starts a print on the screen while we read the file details
        if method == 1046:
            link.state = PRINTING
    link.on_request = flip
    with pytest.raises(SafetyError, match="idle"):
        run(gate.run("start", {"filename": "a.gcode", "slot_map": SLOT_MAP}, "app"))
    assert link.sent == []


def test_start_refused_when_a_tool_is_unmapped(env):
    link, db, gate = env
    with pytest.raises(SafetyError, match="t1"):
        run(gate.run("start", {"filename": "a.gcode", "slot_map": SLOT_MAP[:1]}, "app"))


def test_start_refused_when_mapped_tray_is_empty(env):
    link, db, gate = env
    link.state = replace(IDLE, canvas=[*SLOTS[:3], replace(SLOTS[3], status=0)])
    with pytest.raises(SafetyError, match="empty"):
        run(gate.run("start", {"filename": "a.gcode", "slot_map": SLOT_MAP}, "app"))


# --- print control, delete --------------------------------------------------------------------------

def test_pause_resume_cancel_follow_print_state(env):
    link, db, gate = env
    with pytest.raises(SafetyError):
        run(gate.run("pause", {}, "app"))  # idle: nothing to pause
    link.state = PRINTING
    run(gate.run("pause", {}, "app"))
    with pytest.raises(SafetyError):
        run(gate.run("resume", {}, "app"))  # not paused
    link.state = PAUSED
    run(gate.run("resume", {}, "app"))
    run(gate.run("cancel", {}, "app"))
    assert [m for m, _ in link.sent] == [1021, 1023, 1022]


def test_cannot_delete_the_file_being_printed(env):
    link, db, gate = env
    link.state = PRINTING
    with pytest.raises(SafetyError, match="printing"):
        run(gate.run("delete", {"filename": "a.gcode"}, "app"))
    run(gate.run("delete", {"filename": "b.gcode"}, "app"))
    assert link.sent == [(1047, {"storage_media": "local", "file_path": ["b.gcode"]})]


def test_unknown_action_and_bad_params_refused(env):
    link, db, gate = env
    with pytest.raises(SafetyError):
        run(gate.run("extrude", {}, "app"))
    with pytest.raises(SafetyError):
        run(gate.run("fans", {"name": "heater_fan", "percent": 50}, "app"))
    with pytest.raises(SafetyError):
        run(gate.run("light", {}, "app"))


def test_offline_refused(env):
    link, db, gate = env
    link.state = PrinterState.offline()
    with pytest.raises(SafetyError, match="offline"):
        run(gate.run("light", {"on": True}, "app"))


# --- audit and de-duplication ------------------------------------------------------------------------

def test_every_call_logged_exactly_once(env):
    link, db, gate = env
    run(gate.run("light", {"on": True}, "app"))
    with pytest.raises(SafetyError):
        run(gate.run("temps", {"nozzle": 999}, "app"))
    link.fail = PrinterError("printer error 1009 for method 1029")
    with pytest.raises(PrinterError):
        run(gate.run("light", {"on": False}, "app"))
    r = rows(db)
    assert [(x["action"], x["ok"]) for x in r] == [("light", False), ("temps", False), ("light", True)]
    assert "1009" in r[0]["error"] and "300" in r[1]["error"]
    assert r[2]["source"] == "app" and r[2]["params"] == {"on": True}


def test_duplicate_request_id_sent_once(env):
    link, db, gate = env
    a = run(gate.run("light", {"on": True}, "app", request_id="r1"))
    b = run(gate.run("light", {"on": True}, "app", request_id="r1"))
    assert a == b and link.sent == [(1029, {"power": 1})]
    assert len(rows(db)) == 2 and rows(db)[0]["error"] == "duplicate request_id, not resent"
    run(gate.run("light", {"on": True}, "app", request_id="r2"))
    assert len(link.sent) == 2


def test_duplicate_request_id_expires_after_10s(env, monkeypatch):
    link, db, gate = env
    t = [100.0]
    monkeypatch.setattr("printhub.safety.time.monotonic", lambda: t[0])
    run(gate.run("light", {"on": True}, "app", request_id="r1"))
    t[0] += 10.5
    run(gate.run("light", {"on": True}, "app", request_id="r1"))
    assert len(link.sent) == 2


def test_timeout_on_motion_is_audited_as_unknown_outcome(env):
    from printhub.cc2.link import PrinterTimeout

    link, db, gate = env
    link.fail = PrinterTimeout("no answer to method 2001 within 120 s")
    with pytest.raises(PrinterTimeout):
        run(gate.run("load", {"tray": 3}, "app"))
    assert "may still be doing it" in rows(db)[0]["error"]


# --- nozzle back off after homing (homing preheats it to 140 and leaves it there) ----------------

COLD = replace(IDLE, nozzle_target=0)
HOMING_HOT = replace(IDLE, state="homing", nozzle_target=140)
DONE_HOT = replace(IDLE, nozzle_target=140)


async def _home_then(gate, link, states, step=0.03):
    gate.settle_s, gate.poll_s = 0.1, 0.01
    await gate.run("home", {"axes": "z"}, "app")
    for s in states:
        link.state = s
        await asyncio.sleep(step)
    await asyncio.sleep(0.3)
    if gate._after_home:
        await asyncio.wait_for(gate._after_home, 2)


def test_nozzle_turned_off_after_homing_settles(env):
    link, db, gate = env
    link.state = COLD
    run(_home_then(gate, link, [HOMING_HOT, DONE_HOT]))
    assert link.sent == [(1026, {"homed_axes": "z"}), (1028, {"extruder": 0})]
    row = recent_actions(db, 1)[0]
    assert row["action"] == "temps" and row["source"] == "auto" and row["ok"]


def test_waits_out_a_second_homing_cycle(env):
    link, db, gate = env
    link.state = COLD
    sent_while_homing = []
    link.on_request = lambda m: sent_while_homing.append((m, link.state.state))
    run(_home_then(gate, link, [HOMING_HOT, DONE_HOT, HOMING_HOT, HOMING_HOT, DONE_HOT]))
    assert (1028, "homing") not in sent_while_homing
    assert link.sent[-1] == (1028, {"extruder": 0})


def test_left_alone_if_nozzle_was_already_set(env):
    link, db, gate = env
    link.state = replace(IDLE, nozzle_target=215)
    run(_home_then(gate, link, [replace(HOMING_HOT, nozzle_target=215), replace(DONE_HOT, nozzle_target=215)]))
    assert [m for m, _ in link.sent] == [1026]


def test_left_alone_if_user_sets_a_temperature_meanwhile(env):
    link, db, gate = env
    link.state = COLD

    async def go():
        gate.settle_s, gate.poll_s = 0.2, 0.01
        await gate.run("home", {"axes": "z"}, "app")
        link.state = HOMING_HOT
        await asyncio.sleep(0.03)
        link.state = DONE_HOT
        await gate.run("temps", {"nozzle": 220}, "app")
        await asyncio.wait_for(gate._after_home, 2)
    run(go())
    assert [m for m, _ in link.sent] == [1026, 1028]
    assert link.sent[-1] == (1028, {"extruder": 220})


def test_not_sent_if_a_print_starts(env):
    link, db, gate = env
    link.state = COLD
    run(_home_then(gate, link, [HOMING_HOT, replace(PRINTING, nozzle_target=215)]))
    assert [m for m, _ in link.sent] == [1026]


def test_auto_refill_builds_2004(gate_env=None):
    from printhub.cc2 import methods
    assert methods.build("auto_refill", on=True) == (2004, {"auto_refill": True})


def test_start_sends_printer_check_from_bed_level():
    from printhub.cc2 import methods
    on = methods.build("start", filename="a.gcode", slot_map=[], bed_level=True)[1]["config"]
    off = methods.build("start", filename="a.gcode", slot_map=[], bed_level=False)[1]["config"]
    assert on["printer_check"] is True and off["printer_check"] is False
    assert methods.build("start", filename="a.gcode", slot_map=[])[1]["config"]["printer_check"] is True  # default: level
