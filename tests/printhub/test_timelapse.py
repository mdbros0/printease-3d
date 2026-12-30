import asyncio
from types import SimpleNamespace

import pytest

from printhub import timelapse
from printhub.cc2 import methods
from printhub.safety import Gate, SafetyError

from fakes import IDLE, FakeLink

NAME = "benchy.gcode"
ENTRY = {"task_name": NAME, "begin_time": 1_800_000_000, "time_lapse_video_status": 1,
         "time_lapse_video_url": "picture/benchy.gcode20261208150000"}


def _state(link, entries):
    link.replies[1036] = {"history_task_list": entries}
    gate = SimpleNamespace(calls=[])

    async def run(action, params, source):
        gate.calls.append((action, params, source))
        return {}
    gate.run = run
    return SimpleNamespace(link=link, gate=gate)


async def _no_sleep(_):
    return None


def _row(**kw):
    return {"result": "completed", "printer_filename": NAME, "started": "2027-01-15T08:00:00+00:00", **kw}


def test_builder_accepts_only_the_picture_form():
    assert methods.build("render_timelapse", url="picture/a b.gcode2026") == (1051, {"url": "picture/a b.gcode2026"})
    for bad in ("video/a.mp4", "picture/../x", "picture/a/b", "", "picture/"):
        with pytest.raises(ValueError):
            methods.build("render_timelapse", url=bad)


def test_auto_render_sends_one_render_for_a_completed_print():
    st = _state(FakeLink(IDLE), [ENTRY])
    started = "2027-01-15T08:00:00+00:00"   # 1_800_000_000 s epoch
    out = asyncio.run(timelapse.render_for(st, _row(started=started), sleep=_no_sleep))
    assert out == "render requested"
    assert st.gate.calls == [("render_timelapse", {"url": ENTRY["time_lapse_video_url"]}, "auto")]


@pytest.mark.parametrize("entry,row,expected", [
    ({**ENTRY, "time_lapse_video_status": 2, "time_lapse_video_url": "video/x.mp4"}, {}, "nothing to render"),
    ({**ENTRY, "task_name": "other.gcode"}, {}, "no history entry"),
    (ENTRY, {"result": "cancelled"}, "not a completed print"),
])
def test_auto_render_skips(entry, row, expected):
    st = _state(FakeLink(IDLE), [entry])
    out = asyncio.run(timelapse.render_for(st, _row(**row), sleep=_no_sleep, tries=1))
    assert out == expected and st.gate.calls == []


def test_gate_refuses_a_render_during_a_print():
    from printhub.cc2.state import PrinterState
    import dataclasses
    printing = dataclasses.replace(IDLE, state="printing")
    link = FakeLink(printing)
    gate = Gate.__new__(Gate)
    with pytest.raises(SafetyError):
        gate._check_state("render_timelapse", link.state)


def test_render_endpoint(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from fastapi.testclient import TestClient
    from printhub import auth
    from printhub.app import create_app
    from printhub.cc2.http import PrinterHttp
    from printhub.config import Settings
    from fakes import TOKEN
    link = FakeLink(IDLE, {1036: {"history_task_list": [
        {**ENTRY, "time_lapse_video_url": "picture/benchy.gcode2026"},
        {"task_name": "done.gcode", "begin_time": 1, "time_lapse_video_status": 2, "time_lapse_video_url": "video/done.mp4", "time_lapse_video_size": 5}]}})
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path), link=link, http=PrinterHttp("127.0.0.1", TOKEN, timeout=1))
    with TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50000)) as c:
        auth.set_pin(app.state.db, "4826")
        assert c.post("/api/auth/login", json={"pin": "4826"}).status_code == 200
        r = c.post("/api/timelapses/benchy.gcode2026/render")
        assert r.status_code == 200 and r.json() == {"ok": True, "already": False}
        assert (1051, {"url": "picture/benchy.gcode2026"}) in link.sent
        assert c.post("/api/timelapses/done.mp4/render").json() == {"ok": True, "already": True}
        assert c.post("/api/timelapses/nope/render").status_code == 404


def test_catch_up_renders_a_recent_completed_print_once():
    import sqlite3
    from datetime import datetime, timedelta
    db = sqlite3.connect(":memory:")
    db.execute("create table prints (id integer primary key, printer_filename, started, ended, result)")
    now = datetime.fromisoformat("2027-01-15T10:00:00+00:00")
    db.execute("insert into prints values (1, ?, '2027-01-15T08:00:00+00:00', ?, 'completed')", (NAME, (now - timedelta(hours=1)).isoformat()))
    db.execute("insert into prints values (2, 'old.gcode', '2027-01-10T08:00:00+00:00', ?, 'completed')", ((now - timedelta(days=3)).isoformat(),))
    st = _state(FakeLink(IDLE), [ENTRY])
    st.db = db
    out = asyncio.run(timelapse.catch_up(st, sleep=_no_sleep, now=now))
    assert out == ["render requested"] and len(st.gate.calls) == 1
