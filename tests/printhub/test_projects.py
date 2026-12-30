import json

import pytest

from printhub.db import open_db
from printhub.library.projects import Projects


@pytest.fixture
def db(tmp_path):
    d = open_db(tmp_path / "t.db")
    for mid, name in (("m1", "Chota body"), ("m2", "Chota eyes")):
        d.execute("insert into models (id, name, source, sha256, ext, created, status) values (?,?,?,?,?,?,?)",
                  (mid, name, "upload", mid, "3mf", "2026-01-01", "ready"))
    d.execute("insert into slices (id, model_id, plate, settings_json, status, printer_filename, created) values "
              "('s1','m1',1,'{}','done','chota_body.gcode','2026-01-01'), ('s2','m2',1,'{}','done','eyes.gcode','2026-01-01')")
    return d


def a_print(db, *, slice_id=None, filename="x.gcode", result="completed", started="2030-01-01T10:00:00", ended="2030-01-01T11:00:00"):
    cur = db.execute("insert into prints (slice_id, printer_filename, started, ended, result, grams_json) values (?,?,?,?,?,?)",
                     (slice_id, filename, started, None if result == "printing" else ended, result, json.dumps({})))
    return cur.lastrowid


def test_create_add_items_and_status_from_history(db):
    p = Projects(db)
    pid = p.create("Chota set")["id"]
    body = p.add_item(pid, "m1", 1, copies=2)
    eyes = p.add_item(pid, "m2", 1)
    got = p.get(pid)
    assert [i["model_name"] for i in got["items"]] == ["Chota body", "Chota eyes"]
    assert got["items"][0]["status"] == "to_print" and got["done"] == 0 and got["total"] == 2
    assert got["items"][0]["latest_slice_id"] == "s1"

    a_print(db, slice_id="s1")                                        # by slice id
    good = a_print(db, filename="chota_body.gcode")                   # started from Files: by file name
    a_print(db, slice_id="s1", result="cancelled")                    # cancelled: not done
    bad = a_print(db, slice_id="s2")
    db.execute("insert into print_outcomes (print_id, outcome, updated) values (?, 'problem', 'x')", (bad,))
    got = p.get(pid)
    body_i, eyes_i = got["items"]
    assert (body_i["done_count"], body_i["status"]) == (2, "done")
    assert (eyes_i["done_count"], eyes_i["status"]) == (0, "to_print")   # rated Problem: not done
    a_print(db, slice_id="s2", result="printing")
    assert p.get(pid)["items"][1]["status"] == "printing"
    assert p.get(pid)["done"] == 1
    assert p.list()[0] == {"id": pid, "name": "Chota set", "notes": "", "created": got["created"], "total": 2, "done": 1}
    assert good and body and eyes


def test_prints_before_the_item_was_added_do_not_count(db):
    a_print(db, slice_id="s1", started="2000-01-01T10:00:00", ended="2000-01-01T11:00:00")
    p = Projects(db)
    pid = p.create("Old")["id"]
    p.add_item(pid, "m1", 1)
    assert p.get(pid)["items"][0]["done_count"] == 0


def test_reorder_copies_remove_rename_delete(db):
    p = Projects(db)
    pid = p.create("Set")["id"]
    a = p.add_item(pid, "m1", 1)["id"]
    b = p.add_item(pid, "m2", 1)["id"]
    p.update_item(pid, b, position=0)
    assert [i["id"] for i in p.get(pid)["items"]] == [b, a]
    assert p.update_item(pid, a, copies=3)["copies"] == 3
    p.delete_item(pid, b)
    assert [i["id"] for i in p.get(pid)["items"]] == [a]
    assert p.update(pid, name="Chota", notes="black first")["name"] == "Chota"
    p.delete(pid)
    with pytest.raises(KeyError):
        p.get(pid)
    assert db.execute("select count(*) from project_items").fetchone()[0] == 0
    assert db.execute("select count(*) from models").fetchone()[0] == 2           # models stay


def test_validation(db):
    p = Projects(db)
    for bad in ("", "x" * 81):
        with pytest.raises(ValueError):
            p.create(bad)
    pid = p.create("Set")["id"]
    with pytest.raises(KeyError):
        p.add_item(pid, "nope", 1)
    with pytest.raises(KeyError):
        p.add_item(999, "m1", 1)
    for copies in (0, 100, 1.5):
        with pytest.raises(ValueError):
            p.add_item(pid, "m1", 1, copies=copies)
    iid = p.add_item(pid, "m1", 1)["id"]
    with pytest.raises(ValueError):
        p.update_item(pid, iid, colour=1)
    with pytest.raises(KeyError):
        p.update_item(pid, 999, copies=2)
