import asyncio
import concurrent.futures

import pytest

from printhub.db import open_db
from printhub.library.store import Library
from threemf_build import Obj, Part, build_3mf


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def db(tmp_path):
    return open_db(tmp_path / "printhub.db")


@pytest.fixture
def lib(db, tmp_path):
    ex = concurrent.futures.ThreadPoolExecutor(1)
    yield Library(db, tmp_path / "library", executor=ex)
    ex.shutdown()


def make(tmp_path, name="m.3mf", png=True):
    o = Obj(1, "box", 1, [Part(1)])
    return build_3mf(tmp_path / name, [o], filaments=["#FF0000"],
                     extra={"Metadata/plate_1.png": b"png"} if png else None)


def test_add_reads_plates_and_thumbnails(lib, tmp_path):
    model, dup = run(lib.add(make(tmp_path), "Pasta+Playset_Box.3mf", "phone"))
    assert not dup and model["status"] == "ready" and model["name"] == "Pasta Playset Box"
    assert lib.thumbnail(model["id"], 1).read_bytes() == b"png"
    assert lib.thumbnail(model["id"], 2) is None
    assert model["thumbnail_url"] == f"/api/library/models/{model['id']}/plates/1/thumbnail"
    assert model["info"]["plates"] and lib.info(model).plates
    assert lib.source_path(model).exists() and not (tmp_path / "m.3mf").exists()
    assert lib.get(model["id"]) == model and lib.list() == [model]


def test_duplicate_upload_returns_existing(lib, tmp_path):
    c1, c2 = make(tmp_path, "a.3mf"), make(tmp_path, "b.3mf")
    a, _ = run(lib.add(c1, "a.3mf", "phone"))
    b, dup = run(lib.add(c2, "b.3mf", "phone"))
    assert dup and b["id"] == a["id"] and len(lib.list()) == 1 and not c2.exists()


def test_unreadable_file_marked_failed(lib, tmp_path):
    bad = tmp_path / "bad.3mf"
    bad.write_bytes(b"not a zip")
    m, _ = run(lib.add(bad, "x.3mf", "phone"))
    assert m["status"] == "failed" and m["error"] and m["info"] is None


def test_set_suggested(lib, tmp_path):
    m, _ = run(lib.add(make(tmp_path), "a.3mf", "link", "https://x"))
    m = lib.set_suggested(m["id"], {"layer_height": 0.2}, "use brim")
    assert m["suggested"]["layer_height"] == 0.2 and "updated" in m["suggested"] and m["notes"] == "use brim"
    assert m["source_url"] == "https://x"


def test_slices_roundtrip(lib, tmp_path):
    m, _ = run(lib.add(make(tmp_path), "a.3mf", "phone"))
    s = lib.create_slice(m["id"], 1, {"a": 1})
    assert s["status"] == "queued" and s["settings"] == {"a": 1}
    s = lib.update_slice(s["id"], status="done", stats={"t": 5}, printer_filename="p.gcode",
                         tool_trays=[1, 2])
    assert s["stats"] == {"t": 5} and s["tool_trays"] == [1, 2] and s["finished"]
    assert lib.slice_by_printer_filename("p.gcode")["id"] == s["id"]
    assert lib.slice_by_printer_filename("zz") is None
    assert [x["id"] for x in lib.slices_for(m["id"])] == [s["id"]]


def test_recover_marks_running_slices_failed(lib, tmp_path):
    m, _ = run(lib.add(make(tmp_path), "a.3mf", "phone"))
    s = lib.create_slice(m["id"], 1, {})
    lib.update_slice(s["id"], status="running")
    run(lib.recover())
    got = lib.get_slice(s["id"])
    assert got["status"] == "failed" and "restarted" in got["error"]


def test_recover_rereads_models(lib, db, tmp_path):
    m, _ = run(lib.add(make(tmp_path), "a.3mf", "phone"))
    db.execute("update models set status='reading', info_json=null where id=?", (m["id"],))
    run(lib.recover())
    assert lib.get(m["id"])["status"] == "ready"


def test_delete_refused_while_slicing(lib, tmp_path):
    m, _ = run(lib.add(make(tmp_path), "a.3mf", "phone"))
    s = lib.create_slice(m["id"], 1, {})
    with pytest.raises(ValueError):
        lib.delete(m["id"])
    assert lib.get(m["id"]) and lib.model_dir(m["id"]).exists() and lib.get_slice(s["id"])


def test_delete_removes_files_and_slices(lib, db, tmp_path):
    async def add():
        m, _ = await lib.add(make(tmp_path), "a.3mf", "phone")
        await asyncio.gather(*lib._parts_jobs.values())  # or it still writes files after this loop has closed
        return m
    m = run(add())
    s = lib.create_slice(m["id"], 1, {})
    lib.update_slice(s["id"], status="done")
    db.execute("insert into prints (slice_id, printer_filename, started, result) values (?,?,?,?)",
               (s["id"], "p.gcode", "t", "done"))
    lib.delete(m["id"])
    assert lib.get(m["id"]) is None and not lib.model_dir(m["id"]).exists()
    assert lib.get_slice(s["id"]) is None
    assert db.execute("select count(*) from prints").fetchone()[0] == 1


def test_tables_exist(db):
    names = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
    assert {"models", "slices", "prints", "spools"} <= names


def test_delete_unknown_id_touches_nothing(lib, tmp_path):
    m, _ = run(lib.add(make(tmp_path), "a.3mf", "phone"))
    lib.delete("..")
    lib.delete("0" * 12)
    assert lib.get(m["id"]) and lib.source_path(m).exists()
    assert lib.root.exists()


def test_model_dir_rejects_bad_ids(lib):
    for bad in ("..", "/abs", "a/b", "ABCDEF123456", ""):
        with pytest.raises(ValueError):
            lib.model_dir(bad)
    assert lib.get("..") is None and lib.thumbnail("..", 1) is None


def test_bad_extension_rejected(lib, tmp_path):
    f = tmp_path / "x.exe"
    f.write_bytes(b"x")
    with pytest.raises(ValueError):
        run(lib.add(f, "x.exe", "phone"))
    assert lib.list() == []


def test_cancelled_read_marks_failed(db, tmp_path):
    import threading

    gate = threading.Event()

    class Slow(concurrent.futures.ThreadPoolExecutor):
        def submit(self, fn, *a, **k):
            return super().submit(lambda: (gate.wait(5), fn(*a, **k))[1])

    ex = Slow(1)
    lib = Library(db, tmp_path / "library", executor=ex)
    src = make(tmp_path)

    async def go():
        t = asyncio.create_task(lib.add(src, "a.3mf", "phone"))
        for _ in range(50):
            await asyncio.sleep(0.01)
            if lib.list():
                break
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t

    run(go())
    gate.set()
    ex.shutdown()
    m = lib.list()[0]
    assert m["status"] == "failed" and m["error"] == "upload interrupted"


def test_stl_gets_a_drawn_thumbnail():
    import numpy as np
    from printhub.library.thumb import render_mesh
    # a unit cube as 12 triangles
    v = np.array([[x, y, z] for x in (0, 10) for y in (0, 10) for z in (0, 10)], dtype=float)
    faces = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    png = render_mesh(v, np.array(faces))
    assert png and png.startswith(b"\x89PNG")
    assert render_mesh(v, np.zeros((0, 3), dtype=int)) is None


def test_3mf_without_a_picture_gets_one_drawn(lib, tmp_path):
    model, _ = run(lib.add(make(tmp_path, png=False), "a.3mf", "claude"))
    assert model["thumbnail_url"] == f"/api/library/models/{model['id']}/plates/1/thumbnail"
    assert lib.thumbnail(model["id"], 1).read_bytes().startswith(b"\x89PNG")


def test_older_3mf_without_a_picture_gets_one_on_first_use_and_it_is_kept(lib, tmp_path):
    model, _ = run(lib.add(make(tmp_path, png=False), "a.3mf", "claude"))
    pic = lib.model_dir(model["id"]) / "plate_1.png"
    pic.unlink(missing_ok=True)                      # as for a model added before pictures were drawn
    assert lib.thumbnail(model["id"], 1) == pic and pic.read_bytes().startswith(b"\x89PNG")
    pic.write_bytes(b"mine")
    assert lib.thumbnail(model["id"], 1).read_bytes() == b"mine"


def test_a_3mf_that_cannot_be_drawn_is_tried_once(lib, tmp_path, monkeypatch):
    from printhub.library import store
    model, _ = run(lib.add(make(tmp_path, png=False), "a.3mf", "claude"))
    (lib.model_dir(model["id"]) / "plate_1.png").unlink(missing_ok=True)
    calls = []

    def boom(*a):
        calls.append(a)
        raise ValueError("no mesh")
    monkeypatch.setattr(store, "draw_3mf", boom, raising=False)
    assert lib.thumbnail(model["id"], 1) is None and lib.thumbnail(model["id"], 1) is None
    assert len(calls) == 1
