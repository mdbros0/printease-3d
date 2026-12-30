import asyncio
import json
from datetime import datetime, timedelta

import pytest

from printhub.db import open_db
from printhub.library.maintenance import Maintenance


@pytest.fixture
def db(tmp_path):
    return open_db(tmp_path / "t.db")


def a_print(db, hours):
    end = datetime.now()
    db.execute("insert into prints (printer_filename, started, ended, result, grams_json) values (?,?,?,?,?)",
               ("x.gcode", (end - timedelta(hours=hours)).isoformat(timespec="seconds"), end.isoformat(timespec="seconds"),
                "completed", json.dumps({})))


class Pushes:
    def __init__(self):
        self.events = []

    async def __call__(self, e):
        self.events.append(e)


def test_builtins_seed_once_and_start_not_due(db):
    a_print(db, 10)
    m = Maintenance(db, Pushes())
    tasks = m.list()
    assert [t["name"] for t in tasks][:2] == ["Clean nozzle and wiper", "Clean build plate (deep wash)"]
    assert len(tasks) == 6 and not any(t["due"] for t in tasks) and all(t["since_h"] == 0 for t in tasks)
    Maintenance(db, Pushes())
    assert len(Maintenance(db, Pushes()).list()) == 6


def test_due_tasks_push_once_together_and_done_resets(db):
    push = Pushes()
    m = Maintenance(db, push)
    a_print(db, 60)
    asyncio.run(m.check())
    assert len(push.events) == 1
    e = push.events[0]
    assert e.kind == "maintenance_due" and e.url == "/#maintenance"
    assert "Clean nozzle and wiper" in e.body and "Clean build plate" in e.body
    asyncio.run(m.check())
    assert len(push.events) == 1                     # no repeat while still due
    nozzle = next(t for t in m.list() if t["name"] == "Clean nozzle and wiper")
    assert nozzle["due"] and nozzle["since_h"] == 60
    m.done(nozzle["id"])
    nozzle = next(t for t in m.list() if t["id"] == nozzle["id"])
    assert not nozzle["due"] and nozzle["since_h"] == 0 and nozzle["done_on"]
    a_print(db, 50)
    asyncio.run(m.check())
    assert len(push.events) == 2 and push.events[1].body.startswith("Clean nozzle and wiper")


def test_own_tasks_and_validation(db):
    m = Maintenance(db, Pushes())
    t = m.add("Dry filament box", 24)
    assert t["builtin"] is False and t["interval_h"] == 24
    assert m.update(t["id"], interval_h=48)["interval_h"] == 48
    for bad in ({"interval_h": 0}, {"interval_h": 20000}, {"name": ""}, {"name": "x" * 61}, {"colour": 1}):
        with pytest.raises(ValueError):
            m.update(t["id"], **bad)
    builtin = m.list()[0]
    with pytest.raises(PermissionError):
        m.delete(builtin["id"])
    m.delete(t["id"])
    with pytest.raises(KeyError):
        m.delete(t["id"])
