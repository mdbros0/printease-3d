"""Status-code names and the passive code logger (Phase 1 of the community-ideas plan)."""

import json
from datetime import datetime
from pathlib import Path

from printhub.cc2.state import SUB_STATUS_NAMES, MACHINE_STATUS_NAMES, PrinterState, sub_status_name
from printhub.codelog import CodeLogger

FIXTURE = Path(__file__).parent.parent / "fixtures" / "cc2" / "print-start-pause-resume-stop.jsonl"


def _sub_statuses():
    out = []
    for line in FIXTURE.read_text().splitlines():
        ms = (json.loads(line).get("payload", {}).get("result") or {}).get("machine_status") or {}
        if "sub_status" in ms:
            out.append(ms["sub_status"])
    return out


def test_fixture_pins_2901_and_2902():
    subs = _sub_statuses()
    assert subs.count(2901) == 16 and subs.count(2902) == 1
    assert "auto" in SUB_STATUS_NAMES[2901] and "auto" in SUB_STATUS_NAMES[2902]


def test_table_has_the_planned_codes():
    for c in (2077, 2505, 2901, 2902, 1096, 1906):
        assert c in SUB_STATUS_NAMES
    assert 5 in MACHINE_STATUS_NAMES and 26 in MACHINE_STATUS_NAMES
    assert sub_status_name(99999) == "sub 99999"


def _st(sub, state="printing", progress=10):
    return PrinterState(online=True, state=state, sub_state=sub, progress=progress)


def test_logs_new_sub_status_once_and_transitions(tmp_path):
    log = CodeLogger(tmp_path / "codes.jsonl")
    now = datetime(2026, 1, 1)
    log.feed(_st(2075), now)
    log.feed(_st(2075), now)            # unchanged: nothing
    log.feed(_st(2501, "paused"), now)  # new code + transition
    log.feed(_st(2075), now)            # known code, still a transition
    rows = [json.loads(x) for x in (tmp_path / "codes.jsonl").read_text().splitlines()]
    kinds = [(r["kind"], r["code"]) for r in rows]
    assert kinds == [("new_code", 2075), ("transition", 2075), ("new_code", 2501), ("transition", 2501), ("transition", 2075)]
    t = rows[3]
    assert t["prev_code"] == 2075 and t["state"] == "paused" and t["progress"] == 10


def test_seen_codes_survive_restart_and_offline_is_ignored(tmp_path):
    p = tmp_path / "codes.jsonl"
    CodeLogger(p).feed(_st(2075), datetime(2026, 1, 1))
    log2 = CodeLogger(p)
    log2.feed(PrinterState.offline(), datetime(2026, 1, 1))
    log2.feed(_st(2075), datetime(2026, 1, 1))
    assert not any(json.loads(x)["kind"] == "new_code" for x in p.read_text().splitlines()[2:])


def test_file_is_size_capped(tmp_path):
    p = tmp_path / "codes.jsonl"
    log = CodeLogger(p, max_bytes=2000)
    for i in range(500):
        log.feed(_st(3000 + i, progress=i % 100), datetime(2026, 1, 1))
    assert p.stat().st_size <= 2000 + 400
    assert (tmp_path / "codes.jsonl.1").exists()
