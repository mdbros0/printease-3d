"""Events from state changes, replaying the real print capture where it covers the transition."""

import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from printhub import events
from printhub.cc2.state import PrinterState, StatusTracker, parse_status
from printhub.events import EventWatcher, diff_events

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "cc2"
TZ = datetime.now().astimezone().tzinfo


def capture_states(name):
    """Every state the link would publish while replaying a capture (seed, then 6000 pushes)."""
    lines = [json.loads(x) for x in (FIX / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]
    own = next(x["topic"].split("/")[2] for x in lines
               if x["topic"].endswith("/register_response")).removesuffix("_req")
    t, seeded, out = StatusTracker(), False, []
    for x in lines:
        p = x["payload"]
        if not isinstance(p, dict) or x["dir"] != "in":
            continue
        now = datetime.fromisoformat(x["t"]).replace(tzinfo=TZ)
        if x["topic"].endswith(f"/{own}/api_response") and p.get("method") == 1002 and not seeded:
            t.full(p["result"]); seeded = True
        elif x["topic"].endswith("/api_status") and p.get("method") == 6000 and t.delta(p["result"]):
            pass
        else:
            continue
        s = t.state(now)
        if not out or out[-1] != s:
            out.append(s)
    return out


IDLE = PrinterState(online=True, state="idle", bed_c=24.0, bed_target=0)
PRINTING = replace(IDLE, state="printing", filename="tag.gcode", layer=1, total_layers=40, progress=1,
                   bed_c=55.0, bed_target=55)


def kinds(evs):
    return [e.kind for e in evs]


OFF = PrinterState.offline()


class Clock:
    def __init__(self): self.t = 0.0
    def __call__(self): return self.t


def run(watcher, states):
    out = []
    for s in states:
        out += watcher.feed(s)
    return out


# --- from the real capture ---------------------------------------------------------------------------

def test_capture_start_pause_resume_stop():
    evs = run(EventWatcher(), capture_states("print-start-pause-resume-stop"))
    # reached layer 2, paused, resumed, stopped by hand: no finished/bed_cooled; resume is no event
    assert kinds(evs) == ["started", "first_layer_done", "paused"]
    assert evs[0].body.endswith(".gcode")  # names the file


def test_idle_capture_emits_nothing():
    assert run(EventWatcher(), capture_states("idle-read")) == []


# --- each kind ----------------------------------------------------------------------------------------

def test_started_names_the_file():
    (e,) = diff_events(IDLE, PRINTING)
    assert e.kind == "started" and "tag.gcode" in e.body and not e.snapshot


def test_first_layer_done_on_layer_1_to_2_with_snapshot():
    (e,) = diff_events(PRINTING, replace(PRINTING, layer=2))
    assert e.kind == "first_layer_done" and e.snapshot
    assert diff_events(replace(PRINTING, layer=2), replace(PRINTING, layer=3)) == []
    assert kinds(diff_events(PRINTING, replace(PRINTING, layer=3))) == ["first_layer_done"]  # skipped a push


def test_paused_and_reason_code_shown():
    assert kinds(diff_events(PRINTING, replace(PRINTING, state="paused"))) == ["paused"]
    (e,) = diff_events(PRINTING, replace(PRINTING, state="paused", reason_code=1234))
    assert "1234" in e.body


def test_runout_when_pause_reason_is_a_known_runout_code(monkeypatch):
    monkeypatch.setattr(events, "RUNOUT_REASONS", {777})
    assert kinds(diff_events(PRINTING, replace(PRINTING, state="paused", reason_code=777))) == ["runout"]


def test_error_when_new_exception_codes_appear():
    a = replace(PRINTING, errors=(101,))
    (e,) = diff_events(PRINTING, a)
    assert e.kind == "error" and "101" in e.body
    assert diff_events(a, replace(a, progress=5)) == []  # same codes: no repeat
    assert kinds(diff_events(a, replace(a, errors=(101, 202)))) == ["error"]
    assert kinds(diff_events(IDLE, replace(IDLE, state="emergency stop"))) == ["error"]


def test_finished_on_completed_with_snapshot():
    (e,) = diff_events(replace(PRINTING, layer=40, progress=99), replace(PRINTING, state="completed", progress=100))
    assert e.kind == "finished" and e.snapshot and "tag.gcode" in e.body


def test_finished_when_print_ends_straight_to_idle_at_100():
    assert kinds(diff_events(replace(PRINTING, progress=100), IDLE)) == ["finished"]


def test_cancel_is_not_finished():
    cancelled = replace(PRINTING, state="cancelled", progress=40)
    assert diff_events(replace(PRINTING, progress=40), cancelled) == []
    assert diff_events(cancelled, IDLE) == []
    assert diff_events(replace(PRINTING, progress=40), IDLE) == []


def test_no_duplicate_finished_on_repeated_pushes():
    w = EventWatcher()
    done = replace(PRINTING, state="completed", progress=100)
    evs = run(w, [PRINTING, done, done, replace(done, bed_c=50.0), done])
    assert kinds(evs).count("finished") == 1


def test_bed_cooled_once_after_finished():
    w = EventWatcher(bed_cool_c=40.0)
    done = replace(PRINTING, state="completed", progress=100, bed_target=0)
    evs = run(w, [IDLE, PRINTING, done, replace(done, bed_c=45.0), replace(IDLE, bed_c=39.5),
                  replace(IDLE, bed_c=38.0), replace(IDLE, bed_c=30.0)])
    assert kinds(evs) == ["started", "finished", "bed_cooled"]


def test_bed_cooled_not_after_cancel():
    w = EventWatcher()
    evs = run(w, [PRINTING, replace(PRINTING, state="cancelled"), replace(IDLE, bed_c=30.0)])
    assert "bed_cooled" not in kinds(evs)


def test_bed_cool_threshold_from_settings():
    from printhub.config import Settings
    assert Settings(token="t").bed_cool_c == 40.0
    w = EventWatcher(bed_cool_c=30.0)
    done = replace(PRINTING, state="completed", progress=100)
    assert "bed_cooled" not in kinds(run(w, [PRINTING, done, replace(IDLE, bed_c=35.0)]))


# --- offline / reconnect --------------------------------------------------------------------------

def test_offline_mid_print_notifies_once():
    c = Clock()
    w = EventWatcher(clock=c)
    assert kinds(run(w, [IDLE, PRINTING, OFF])) == ["started"]
    assert w.wait() == 60 and w.tick() == []
    c.t = 60
    assert w.wait() == 0
    (e,) = w.tick()
    assert e.kind == "offline" and "tag.gcode" in e.body
    c.t = 500
    assert w.wait() is None and w.tick() == [] and run(w, [OFF]) == []


@pytest.mark.parametrize("gap", [4, 43])  # both seen on Dec 23
def test_a_short_dropout_is_silent(gap):
    c = Clock()
    w = EventWatcher(clock=c)
    run(w, [IDLE, PRINTING, OFF])
    c.t = gap
    assert run(w, [replace(PRINTING, progress=2)]) == []
    c.t = 500
    assert w.wait() is None and w.tick() == []


def test_repeated_offline_states_do_not_restart_the_wait():
    c = Clock()
    w = EventWatcher(clock=c)
    run(w, [PRINTING, OFF])
    c.t = 40
    assert run(w, [OFF]) == [] and w.wait() == 20
    c.t = 61
    assert kinds(run(w, [OFF])) == ["offline"]


def test_offline_while_idle_is_quiet():
    assert run(EventWatcher(), [IDLE, PrinterState.offline()]) == []


def test_reconnect_with_same_state_emits_no_started():
    w = EventWatcher()
    assert run(w, [replace(PRINTING, layer=5), OFF, replace(PRINTING, layer=6)]) == []


def test_first_state_after_startup_is_baseline_not_started():
    assert run(EventWatcher(), [PrinterState.offline(), replace(PRINTING, layer=5)]) == []


def test_finished_while_offline_is_reported_on_reconnect():
    c = Clock()
    w = EventWatcher(clock=c)
    run(w, [replace(PRINTING, progress=99), OFF])
    c.t = 90
    assert kinds(w.tick()) == ["offline"]
    assert kinds(run(w, [replace(PRINTING, state="completed", progress=100)])) == ["finished"]


# --- state fields used above -------------------------------------------------------------------------

def test_state_parses_exception_codes_and_reason():
    raw = {"machine_status": {"status": 2, "sub_status": 2502, "sub_status_reason_code": 55,
                              "exception_status": [101, {"code": 202}, "x"]},
           "print_status": {"state": "paused", "filename": "a.gcode"}}
    s = parse_status(raw, datetime.now(TZ))
    assert s.errors == (101, 202) and s.reason_code == 55
    assert parse_status({"machine_status": {"exception_status": "bad"}}, datetime.now(TZ)).errors == ()


def test_started_waits_for_the_filename_push():
    # real capture: "printing" arrives one push before print_status.filename
    w = EventWatcher()
    nameless = replace(PRINTING, filename=None, layer=0)
    assert w.feed(IDLE) == [] and w.feed(nameless) == []
    (e,) = w.feed(replace(nameless, filename="tag.gcode"))
    assert e.kind == "started" and "tag.gcode" in e.body


def test_started_sent_anyway_if_filename_never_comes():
    w = EventWatcher()
    nameless = replace(PRINTING, filename=None, layer=0)
    evs = run(w, [IDLE] + [replace(nameless, progress=i) for i in range(6)])
    assert kinds(evs) == ["started"]


def test_known_exception_code_is_named():
    (e,) = diff_events(PRINTING, replace(PRINTING, errors=(1026,)))
    assert "no bed mesh" in e.body


def test_power_loss_recovery_event():
    (e,) = diff_events(IDLE, replace(IDLE, state="power loss recovery"))
    assert e.kind == "error" and "power loss" in e.title.lower()
    assert diff_events(replace(IDLE, state="power loss recovery"), replace(IDLE, state="power loss recovery")) == []


def test_api_error_names():
    from printhub.cc2.state import api_error_name
    assert api_error_name(1009) == "1009 (printer busy)" and api_error_name(4242) == "4242"


def test_state_parses_auto_refill():
    from datetime import datetime
    assert parse_status({"canvas_info": {"auto_refill": True}}, datetime.now(TZ)).auto_refill is True
    assert parse_status({}, datetime.now(TZ)).auto_refill is None


def test_finished_on_sub_status_2077_at_99_percent():
    # captured 2026-12-09: printing 99% sub 2077 -> idle sub 0 progress 0, never 100%
    last = replace(PRINTING, progress=99, sub_state=2077)
    assert "finished" in kinds(diff_events(last, replace(IDLE, progress=0)))
    assert "finished" not in kinds(diff_events(replace(PRINTING, progress=99, sub_state=2075), replace(IDLE, progress=0)))


def test_exception_109_is_a_runout_and_not_also_an_error_or_a_pause():
    evs = diff_events(PRINTING, replace(PRINTING, state="paused", errors=(109,)))
    assert kinds(evs) == ["runout"]
    # the code can arrive a push after the pause
    assert kinds(diff_events(replace(PRINTING, state="paused"), replace(PRINTING, state="paused", errors=(109,)))) == ["runout"]
    assert kinds(diff_events(PRINTING, replace(PRINTING, errors=(109, 1026)))) == ["runout", "error"]


@pytest.mark.parametrize("away", [5, 90])
def test_a_print_lost_during_an_outage_is_reported(away):
    c = Clock()
    w = EventWatcher(clock=c)
    run(w, [PRINTING, OFF])
    c.t = away
    before = kinds(w.tick())
    (e,) = w.feed(replace(IDLE, state="initializing"))
    assert e.kind == "offline" and "not printing" in e.title and before == (["offline"] if away > 60 else [])
    assert w.feed(IDLE) == []  # once


def test_a_print_cancelled_or_finished_during_an_outage_is_not_called_lost():
    for end, want in ((replace(PRINTING, state="cancelled"), []), (replace(PRINTING, state="completed", progress=100), ["finished"])):
        assert kinds(run(EventWatcher(), [PRINTING, OFF, end])) == want
