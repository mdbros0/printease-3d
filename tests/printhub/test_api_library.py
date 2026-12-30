import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from orcaslicer_mcp import orca
from printhub import defaults
from printhub import auth
from printhub.app import create_app
from printhub.cc2.http import PrinterHttp
from printhub.config import Settings
from printhub.library.store import Library

from fakes import IDLE, TOKEN, FakeLink
from threemf_build import Obj, Part, build_3mf

PIN = "4826"
PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(50))
BALANCED = "0.20 Balanced – PrintEase"
THREADS = "0.16 Threads – PrintEase"


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(token=TOKEN, data_dir=tmp_path), link=FakeLink(IDLE),
                     http=PrinterHttp("127.0.0.1", TOKEN, timeout=1))
    ex = ThreadPoolExecutor(1)
    app.state.library = Library(app.state.db, tmp_path / "library", executor=ex)
    with TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50000)) as c:
        auth.set_pin(app.state.db, PIN)
        assert c.post("/api/auth/login", json={"pin": PIN}).status_code == 200
        yield app, c, tmp_path
    ex.shutdown()


def make_3mf(tmp_path, name="Box.3mf", png=PNG):
    (tmp_path / "src").mkdir(exist_ok=True)
    p = build_3mf(tmp_path / "src" / name, [Obj(1, "box", 1, [Part(1)])], filaments=["#FF0000"],
                  extra={"Metadata/plate_1.png": png})
    return p.read_bytes()


def upload(c, tmp_path, name="Box.3mf", **data):
    return c.post("/api/library/upload", files={"file": (name, make_3mf(tmp_path, name))}, data=data)


def test_upload_lists_and_gets_model(env):
    app, c, tmp = env
    r = upload(c, tmp)
    assert r.status_code == 200
    body = r.json()
    assert body["model"]["status"] == "ready" and body["duplicate"] is False
    assert body["model"]["source"] == "phone"
    mid = body["model"]["id"]
    assert [m["id"] for m in c.get("/api/library/models").json()] == [mid]
    one = c.get(f"/api/library/models/{mid}").json()
    assert one["id"] == mid and one["slices"] == []
    assert c.get("/api/library/models/nope").status_code == 404
    again = c.post("/api/library/upload", files={"file": ("Box.3mf", (tmp / "src" / "Box.3mf").read_bytes())})
    assert again.json()["duplicate"] is True  # the same bytes: a rebuilt zip holds the new time
    assert not list((tmp / "tmp").iterdir())


def test_upload_rejects_gcode(env):
    app, c, tmp = env
    r = c.post("/api/library/upload", files={"file": ("a.gcode", b"G1")})
    assert r.status_code == 400
    assert r.json()["detail"] == "only .3mf and .stl go in the library; .gcode goes to the printer"


def test_upload_requires_login(env):
    app, c, tmp = env
    anon = TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50001))
    assert anon.post("/api/library/upload", files={"file": ("a.stl", b"x")}).status_code == 401
    assert anon.get("/api/library/models").status_code == 401


def test_upload_source_field(env):
    app, c, tmp = env
    assert upload(c, tmp, source="claude").status_code == 403
    assert upload(c, tmp, source="bogus").status_code == 400
    key = app.state.mcp_key
    r = c.post("/api/library/upload", files={"file": ("C.3mf", make_3mf(tmp, "C.3mf", PNG + b"2"))},
               data={"source": "claude"}, headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 200 and r.json()["model"]["source"] == "claude"


def test_upload_zip_adds_every_model_file(env):
    import io, zipfile
    app, c, tmp = env
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("shelves/A.3mf", make_3mf(tmp, "A.3mf", PNG + b"a"))
        z.writestr("hooks/B.3mf", make_3mf(tmp, "B.3mf", PNG + b"b"))
        z.writestr("readme.txt", b"hi")
        z.writestr("../evil.3mf", b"x")
    r = c.post("/api/library/upload", files={"file": ("all.zip", buf.getvalue())}, data={"source": "phone"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["added"] == 2 and j["duplicates"] == 0 and len(c.get("/api/library/models").json()) == 2
    again = c.post("/api/library/upload", files={"file": ("all.zip", buf.getvalue())}, data={"source": "phone"}).json()
    assert again["added"] == 0 and again["duplicates"] == 2 and again["duplicate"] is True
    assert c.post("/api/library/upload", files={"file": ("bad.zip", b"nope")}).status_code == 400
    empty = io.BytesIO()
    with zipfile.ZipFile(empty, "w") as z:
        z.writestr("a.txt", b"x")
    assert c.post("/api/library/upload", files={"file": ("e.zip", empty.getvalue())}).status_code == 400


def test_upload_too_large_cleans_tmp(env, monkeypatch):
    from printhub.api import library
    app, c, tmp = env
    monkeypatch.setattr(library, "MAX_UPLOAD", 1000)
    r = c.post("/api/library/upload", files={"file": ("a.stl", b"x" * 5000)})
    assert r.status_code == 413
    assert not list((tmp / "tmp").glob("*"))


def test_delete_model_and_refused_while_slicing(env):
    app, c, tmp = env
    mid = upload(c, tmp).json()["model"]["id"]
    lib = app.state.library
    s = lib.create_slice(mid, 1, {})
    lib.update_slice(s["id"], status="running")
    assert c.delete(f"/api/library/models/{mid}").status_code == 409
    lib.update_slice(s["id"], status="done")
    assert c.delete(f"/api/library/models/{mid}").status_code == 200
    assert c.get(f"/api/library/models/{mid}").status_code == 404


def test_plate_thumbnail(env):
    app, c, tmp = env
    mid = upload(c, tmp).json()["model"]["id"]
    r = c.get(f"/api/library/models/{mid}/plates/1/thumbnail")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content == PNG
    assert c.get(f"/api/library/models/{mid}/plates/9/thumbnail").status_code == 404


def test_suggested_settings_roundtrip(env):
    app, c, tmp = env
    mid = upload(c, tmp).json()["model"]["id"]
    r = c.put(f"/api/library/models/{mid}/suggested",
              json={"process": THREADS, "overrides": {"infill_pct": 30}, "notes": "print slowly"})
    assert r.status_code == 200
    m = c.get(f"/api/library/models/{mid}").json()
    assert m["suggested"].pop("updated")
    assert m["suggested"] == {"process": THREADS, "overrides": {"infill_pct": 30}}
    assert m["notes"] == "print slowly"
    assert c.put("/api/library/models/nope/suggested", json={}).status_code == 404


def test_presets_lists_alex_first(env, monkeypatch):
    app, c, tmp = env
    root = tmp / "profiles"
    for folder, name in (("PrintEase", BALANCED), ("PrintEase", THREADS), ("ECC2", "0.20mm Standard @Elegoo CC2 0.4 nozzle"),
                         ("ECC2", "0.08mm Fine @Elegoo CC2 0.4 nozzle"), ("ECC2", "0.20mm Other @Elegoo CC2 0.6 nozzle")):
        d = root / "Elegoo" / "process" / folder
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{name}.json").write_text(json.dumps({"name": name, "instantiation": "true"}), encoding="utf-8")
    monkeypatch.setattr(orca, "find_exe", lambda: tmp / "orca.exe")
    monkeypatch.setattr(orca, "profiles_root", lambda exe: root)
    body = c.get("/api/library/presets").json()
    assert body["default"] == BALANCED
    assert body["process"][:2] == [THREADS, BALANCED]
    assert "0.20mm Standard @Elegoo CC2 0.4 nozzle" in body["process"]
    assert not any("0.6 nozzle" in n for n in body["process"])
    assert len(body["process"]) == len(set(body["process"]))


def test_own_presets_in_the_data_folder_come_first(env, monkeypatch):
    app, c, tmp = env
    root = tmp / "profiles"
    own = tmp / "own"
    for d, name in ((root / "Elegoo/process/PrintEase", BALANCED), (own / "process", "0.20 Balanced – Mine"),
                    (own / "process", "0.16 Threads – Mine")):
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{name}.json").write_text(json.dumps({"name": name, "instantiation": "true"}), encoding="utf-8")
    monkeypatch.setenv("ORCA_USER_PROFILES", str(own))
    monkeypatch.setattr(defaults._now, "tag", "Mine")
    monkeypatch.setattr(orca, "find_exe", lambda: tmp / "orca.exe")
    monkeypatch.setattr(orca, "profiles_root", lambda exe: root)
    body = c.get("/api/library/presets").json()
    assert body["default"] == "0.20 Balanced – Mine"
    assert body["process"][:2] == ["0.16 Threads – Mine", "0.20 Balanced – Mine"]


def test_slow_model_reread_does_not_block_startup(tmp_path):
    import threading
    from printhub import library as _l  # noqa: F401

    gate = threading.Event()

    class Gated(ThreadPoolExecutor):
        def submit(self, fn, *a, **k):
            return super().submit(lambda: (gate.wait(10), fn(*a, **k))[1])

    app = create_app(Settings(token=TOKEN, data_dir=tmp_path), link=FakeLink(IDLE),
                     http=PrinterHttp("127.0.0.1", TOKEN, timeout=1))
    ex = Gated(1)
    lib = app.state.library = Library(app.state.db, tmp_path / "library", executor=ex)
    mid = "aaaaaaaaaaaa"
    (tmp_path / "library" / mid).mkdir(parents=True)
    make_src = build_3mf(tmp_path / "library" / mid / "source.3mf", [Obj(1, "box", 1, [Part(1)])])
    app.state.db.execute("insert into models (id, name, source, sha256, ext, created, status) "
                         "values (?,?,?,?,?,?, 'reading')", (mid, "x", "phone", "h", "3mf", "2026-01-01"))
    assert make_src.exists()
    with TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50000)) as c:
        auth.set_pin(app.state.db, PIN)
        assert c.post("/api/auth/login", json={"pin": PIN}).status_code == 200
        assert c.get("/api/status").status_code == 200  # served while the re-read is blocked
        assert lib.get(mid)["status"] == "reading"
        gate.set()
    ex.shutdown()


def test_import_slice_creates_claude_model_and_done_slice(env, monkeypatch):
    app, c, tmp = env
    mcp = auth.Principal(source="mcp")
    app.dependency_overrides[auth.require_session] = lambda: mcp
    gcode = (b"; estimated printing time (normal mode) = 10m 5s\n; total filament used [g] = 3.50\n"
             b"; total layer number: 12\nG28\n; LAYER_CHANGE\nG1 X1\n")
    box = make_3mf(tmp)   # built once: a zip stamps the time, so two builds a second apart are different files
    files = {"model": ("Box.3mf", box), "gcode": ("box.gcode", gcode)}
    data = {"settings_json": json.dumps({"process": "P", "tool_trays": [2]})}
    r = c.post("/api/library/import-slice", files=files, data=data)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["model"]["source"] == "claude" and b["duplicate"] is False
    sl = b["slice"]
    assert sl["status"] == "done" and sl["plate"] == 1 and sl["tool_trays"] == [2]
    assert sl["stats"]["filament_g"] == 3.5 and sl["stats"]["layers"] == 12
    assert sl["settings"]["process"] == "P"
    assert c.get(f"/api/slices/{sl['id']}/gcode").status_code == 200
    r2 = c.post("/api/library/import-slice", files={"model": ("Box.3mf", box),
                                                    "gcode": ("box.gcode", gcode)})
    assert r2.json()["duplicate"] is True and r2.json()["model"]["id"] == b["model"]["id"]
    assert len(c.get(f"/api/library/models/{b['model']['id']}").json()["slices"]) == 2


def test_import_slice_is_mcp_only(env):
    app, c, tmp = env
    r = c.post("/api/library/import-slice", files={"model": ("Box.3mf", make_3mf(tmp)),
                                                   "gcode": ("b.gcode", b"G28\n")})
    assert r.status_code == 403


def test_import_slice_failure_leaves_no_queued_slice(env, monkeypatch):
    from printhub.api import library as api_library

    app, c, tmp = env
    app.dependency_overrides[auth.require_session] = lambda: auth.Principal(source="mcp")

    def boom(*a):
        raise OSError("disk full")
    monkeypatch.setattr(api_library, "_store_gcode", boom)
    with pytest.raises(OSError):
        c.post("/api/library/import-slice", files={"model": ("Box.3mf", make_3mf(tmp)),
                                                   "gcode": ("b.gcode", b"G28\n")})
    mid = c.get("/api/library/models").json()[0]["id"]
    sl = c.get(f"/api/library/models/{mid}").json()["slices"]
    assert [x["status"] for x in sl] == ["failed"] and "disk full" in sl[0]["error"]
    assert c.delete(f"/api/library/models/{mid}").status_code == 200


def test_suggested_rejects_bad_overrides(env):
    app, c, tmp = env
    mid = upload(c, tmp).json()["model"]["id"]
    for bad in ({"bogus": 1}, {"infill_pct": 500}, {"supports": "weird"}):
        r = c.put(f"/api/library/models/{mid}/suggested", json={"overrides": bad})
        assert r.status_code == 400, bad
    assert c.put(f"/api/library/models/{mid}/suggested", json={"process": " "}).status_code == 400


def test_delete_refused_while_model_is_reading(env):
    app, c, tmp = env
    mid = upload(c, tmp).json()["model"]["id"]
    app.state.db.execute("update models set status='reading' where id=?", (mid,))
    assert c.delete(f"/api/library/models/{mid}").status_code == 409


def test_parts_route_lazy_build(env):
    app, c, tmp = env
    mid = upload(c, tmp).json()["model"]["id"]
    f = app.state.library.parts_path(mid, 1)
    wait_for(lambda: f.is_file() and app.state.library.get(mid)["info"]["plates"][0]["height_mm"] == 10.0)
    f.unlink()                              # lazily rebuilt on request
    r = c.get(f"/api/library/models/{mid}/plates/1/parts")
    assert r.status_code == 200 and r.headers["content-type"] == "application/octet-stream"
    assert "content-encoding" not in r.headers
    assert r.content[:2] == bytes([0x1F, 0x8B]) and f.is_file()
    assert c.get(f"/api/library/models/{mid}/plates/2/parts").status_code == 404
    assert c.get("/api/library/models/aaaaaaaaaaaa/plates/1/parts").status_code == 404


def wait_for(cond, timeout=20):
    import time
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return
        time.sleep(0.05)
    raise AssertionError("condition not met in time")


def test_upload_ready_before_parts_build(env, monkeypatch):
    import threading
    from printhub.library import store
    app, c, tmp = env
    gate = threading.Event()
    real = store.build_parts_files

    def slow(path, info, dest):
        gate.wait(20)
        return real(path, info, dest)

    monkeypatch.setattr(store, "build_parts_files", slow)
    m = upload(c, tmp).json()["model"]
    assert m["status"] == "ready" and m["info"]["plates"][0]["height_mm"] is None
    mid = m["id"]
    assert not app.state.library.parts_path(mid, 1).exists()
    gate.set()
    wait_for(lambda: app.state.library.get(mid)["info"]["plates"][0]["height_mm"] == 10.0)
    assert app.state.library.parts_path(mid, 1).is_file()


def test_arrange_timeout_is_a_readable_error(env, monkeypatch):
    import subprocess
    from printhub.library import edits
    app, c, tmp = env
    mid = upload(c, tmp).json()["model"]["id"]

    def slow(*a, **k):
        raise subprocess.TimeoutExpired("orca", 180)
    monkeypatch.setattr(edits, "arrange_plate", slow)
    r = c.post(f"/api/library/models/{mid}/plates/1/arrange", json={"parts": [{"id": "1#0", "include": True}]})
    assert r.status_code == 504 and "too long" in r.json()["detail"]


def test_arrange_works_on_the_lightweight_shell(env, monkeypatch):
    from printhub.library import edits
    app, c, tmp = env
    mid = upload(c, tmp).json()["model"]["id"]
    seen = []

    def fake(source, info, n, parts, **k):
        seen.append(source.name)
        return parts
    monkeypatch.setattr(edits, "arrange_plate", fake)
    r = c.post(f"/api/library/models/{mid}/plates/1/arrange", json={"parts": [{"id": "1#0", "include": True}]})
    assert r.status_code == 200 and seen == ["source.arrange.3mf"]


def test_delete_many_models(env):
    app, c, tmp = env
    lib = app.state.library
    ids = [c.post("/api/library/upload", files={"file": (f"B{i}.3mf", make_3mf(tmp, f"B{i}.3mf", PNG + bytes([i])))}
              ).json()["model"]["id"] for i in range(3)]
    assert len(set(ids)) == 3
    s = lib.create_slice(ids[1], 1, {})
    lib.update_slice(s["id"], status="running")
    r = c.post("/api/library/models/delete", json={"ids": [ids[0], ids[1], "nope", ids[0]]})
    assert r.status_code == 200
    body = r.json()
    assert body["deleted"] == [ids[0]]
    assert [x["id"] for x in body["skipped"]] == [ids[1]] and "slice" in body["skipped"][0]["reason"]
    assert body["missing"] == ["nope"]
    assert c.get(f"/api/library/models/{ids[0]}").status_code == 404
    assert c.get(f"/api/library/models/{ids[1]}").status_code == 200
    assert not lib.model_dir(ids[0]).exists()
    again = c.post("/api/library/models/delete", json={"ids": [ids[0]]}).json()  # idempotent
    assert again == {"deleted": [], "skipped": [], "missing": [ids[0]]}
    lib.update_slice(s["id"], status="done")
    assert c.post("/api/library/models/delete", json={"ids": [ids[1], ids[2]]}).json()["deleted"] == [ids[1], ids[2]]


def test_delete_many_requires_login_and_limit(env):
    app, c, tmp = env
    anon = TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50001))
    assert anon.post("/api/library/models/delete", json={"ids": ["a"]}).status_code == 401
    assert c.post("/api/library/models/delete", json={"ids": [str(i) for i in range(201)]}).status_code == 400
    assert c.post("/api/library/models/delete", json={"ids": [str(i) for i in range(200)]}).status_code == 200
