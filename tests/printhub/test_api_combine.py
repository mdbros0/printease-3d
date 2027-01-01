import shutil
import time
import zipfile

from test_api_library import env  # noqa: F401  (the logged-in app fixture)
from threemf_build import Obj, Part, build_3mf

import printhub.api.library as api
from printhub.library.combine import CombineError


def _add(c, tmp, name, plates=None):
    objs = [Obj(i, f"o{i}", 1, [Part(i)]) for i in range(1, 1 + max(1, len(plates or [[1]])))]
    p = build_3mf(tmp / name, objs, plates=plates, filaments=["#FFFFFF"])
    mid = c.post("/api/library/upload", files={"file": (name, p.read_bytes())}).json()["model"]["id"]
    for _ in range(100):
        if c.get(f"/api/library/models/{mid}").json()["status"] == "ready":
            break
        time.sleep(0.02)
    return mid


def test_combine_adds_a_new_model_and_remembers_its_sources(env, monkeypatch):  # noqa: F811
    app, c, tmp = env
    seen = {}

    def fake(items, process, work, mode="layers", supports=False, **_):
        seen["mode"] = mode
        seen["plates"] = [(r["id"], n) for r, _s, _i, n in items]
        seen["process"] = process
        work.mkdir(parents=True, exist_ok=True)
        shutil.copy(items[0][1], work / "result.3mf")
        with zipfile.ZipFile(work / "result.3mf", "a") as z:   # a different file, not a duplicate of the source
            z.writestr("Metadata/combined.txt", "x")
        return work / "result.3mf"
    monkeypatch.setattr(api, "build_combined", fake)
    monkeypatch.setattr(api, "designer_overrides", lambda path: {})
    mid = _add(c, tmp, "Head.3mf", plates=[[1], [2]])
    s = app.state.library.create_slice(mid, 2, {})
    app.state.library.update_slice(s["id"], status="done", stats={"estimated_time": "1h 2m 3s", "tool_changes": 0})
    r = c.post("/api/library/combine", json={"items": [{"model_id": mid, "plate": 1}, {"model_id": mid, "plate": 2}],
                                             "process": "0.16 Display – PrintEase"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["model"]["name"] == "Head – combined" and body["model"]["id"] != mid
    assert seen == {"plates": [(mid, 1), (mid, 2)], "process": "0.16 Display – PrintEase", "mode": "layers"}
    got = c.get(f"/api/library/models/{body['model']['id']}").json()
    assert got["suggested"]["process"] == "0.16 Display – PrintEase"
    # the test parts are 10 x 10 mm: tiny pieces get a 3 mm outer brim (inside a combined file they are joined into one object)
    assert got["suggested"]["overrides"] == {"brim_type": "outer_only", "brim_width": 3}
    assert got["notes"] == "Combined from: Head plate 1, Head plate 2"
    src = c.get(f"/api/library/models/{body['model']['id']}/combined").json()["sources"]
    assert [(s["model_id"], s["plate"], s["seconds"]) for s in src] == [(mid, 1, None), (mid, 2, 3723)]
    assert c.get(f"/api/library/models/{mid}/combined").status_code == 404
    assert c.delete(f"/api/library/models/{body['model']['id']}").status_code == 200
    assert app.state.db.execute("select count(*) from combined").fetchone()[0] == 0


def test_combine_refusals(env, monkeypatch):  # noqa: F811
    app, c, tmp = env
    mid = _add(c, tmp, "Box.3mf", plates=[[1], [2]])
    one = {"items": [{"model_id": mid, "plate": 1}], "process": "P"}
    assert c.post("/api/library/combine", json=one).status_code == 400
    gone = {"items": [{"model_id": mid, "plate": 1}, {"model_id": "000000000000", "plate": 1}], "process": "P"}
    assert c.post("/api/library/combine", json=gone).status_code == 404

    def nope(items, process, work, mode="layers", supports=False, **_):
        raise CombineError("Needs 5 colours; CANVAS holds 4")
    monkeypatch.setattr(api, "build_combined", nope)
    two = {"items": [{"model_id": mid, "plate": 1}, {"model_id": mid, "plate": 2}], "process": "P"}
    r = c.post("/api/library/combine", json=two)
    assert r.status_code == 422 and r.json()["detail"] == "Needs 5 colours; CANVAS holds 4"


def test_one_at_a_time_sets_the_print_order(env, monkeypatch):  # noqa: F811
    app, c, tmp = env
    seen = {}

    def fake(items, process, work, mode="layers", supports=False, **_):
        seen["mode"] = mode
        work.mkdir(parents=True, exist_ok=True)
        shutil.copy(items[0][1], work / "result.3mf")
        with zipfile.ZipFile(work / "result.3mf", "a") as z:
            z.writestr("Metadata/combined.txt", "y")
        return work / "result.3mf"
    monkeypatch.setattr(api, "build_combined", fake)
    # the designer's own settings come along (their layer height does not: the chosen process sets it)
    monkeypatch.setattr(api, "designer_overrides", lambda path: {"layer_height": 0.16, "supports": True, "support_style": "trees",
                                                                 "sparse_infill_density": 10})
    mid = _add(c, tmp, "Eyes.3mf", plates=[[1], [2]])
    r = c.post("/api/library/combine", json={"items": [{"model_id": mid, "plate": 1}, {"model_id": mid, "plate": 2}],
                                             "process": "P", "mode": "object"})
    assert r.status_code == 200 and seen["mode"] == "object"
    assert c.get(f"/api/library/models/{r.json()['model']['id']}").json()["suggested"]["overrides"] == {"print_sequence": "by object", "brim_type": "outer_only", "brim_width": 3}   # the designer's stay in the file
    bad = c.post("/api/library/combine", json={"items": [{"model_id": mid, "plate": 1}, {"model_id": mid, "plate": 2}],
                                               "process": "P", "mode": "sideways"})
    assert bad.status_code == 422


def test_slice_the_sources_that_have_no_slice_yet(env, monkeypatch):  # noqa: F811
    from printhub.cc2.state import Slot

    app, c, tmp = env

    def fake(items, process, work, mode="layers", supports=False, **_):
        work.mkdir(parents=True, exist_ok=True)
        shutil.copy(items[0][1], work / "result.3mf")
        with zipfile.ZipFile(work / "result.3mf", "a") as z:
            z.writestr("Metadata/combined.txt", "z")
        return work / "result.3mf"
    monkeypatch.setattr(api, "build_combined", fake)
    monkeypatch.setattr(api, "designer_overrides", lambda path: {"supports": True})
    mid = _add(c, tmp, "Pair.3mf", plates=[[1], [2]])
    done = app.state.library.create_slice(mid, 1, {})
    app.state.library.update_slice(done["id"], status="done", stats={"estimated_time": "5m"})
    combined = c.post("/api/library/combine", json={"items": [{"model_id": mid, "plate": 1}, {"model_id": mid, "plate": 2}],
                                                    "process": "P"}).json()["model"]["id"]
    sent = []
    app.state.slicer.canvas = lambda: [Slot(0, 2, "PLA", "Unveil White", "#FEFEFE", 1)]
    monkeypatch.setattr(app.state.slicer, "submit", lambda model_id, req: sent.append((model_id, req)) or {"id": "x"})
    r = c.post(f"/api/library/models/{combined}/combined/slice-sources")
    assert r.status_code == 200 and r.json() == {"queued": 1}
    (model_id, req), = sent
    assert (model_id, req.plate, req.process) == (mid, 2, "P")        # plate 1 already has a slice
    assert req.slots == {1: 2}                                          # white -> the white slot
    assert req.overrides["supports"] is True                            # the designer's settings
    assert c.post(f"/api/library/models/{mid}/combined/slice-sources").status_code == 404


def test_no_brim_when_every_part_is_big_enough(env, monkeypatch):  # noqa: F811
    app, c, tmp = env

    def fake(items, process, work, mode="layers", supports=False, **_):
        work.mkdir(parents=True, exist_ok=True)
        shutil.copy(items[0][1], work / "result.3mf")
        with zipfile.ZipFile(work / "result.3mf", "a") as z:
            z.writestr("Metadata/combined.txt", "z")
        return work / "result.3mf"
    monkeypatch.setattr(api, "build_combined", fake)
    monkeypatch.setattr(api, "designer_overrides", lambda path: {})
    monkeypatch.setattr(api, "has_small_part", lambda items: False)
    mid = _add(c, tmp, "Big.3mf", plates=[[1], [2]])
    r = c.post("/api/library/combine", json={"items": [{"model_id": mid, "plate": 1}, {"model_id": mid, "plate": 2}], "process": "P"})
    assert r.status_code == 200
    assert "overrides" not in c.get(f"/api/library/models/{r.json()['model']['id']}").json()["suggested"]


def test_designer_notes_route(env, monkeypatch):  # noqa: F811
    app, c, tmp = env
    mid = _add(c, tmp, "Notes.3mf")
    seen = {}

    def fake(path):
        seen["path"] = path
        return {"title": "T", "designer": "D", "text": "Glue it", "hints": [{"id": "glue", "label": "Glue the parts together"}]}
    monkeypatch.setattr(api, "read_notes", fake)
    r = c.get(f"/api/library/models/{mid}/notes")
    assert r.status_code == 200 and r.json()["hints"][0]["id"] == "glue"
    assert seen["path"].suffix == ".3mf"
    monkeypatch.setattr(api, "read_notes", lambda path: None)
    assert c.get(f"/api/library/models/{mid}/notes").json() == {"title": "", "designer": "", "text": "", "hints": []}
    assert c.get("/api/library/models/nope/notes").status_code == 404


def test_combine_arranges_for_supports_when_a_plate_uses_them(env, monkeypatch):  # noqa: F811
    app, c, tmp = env
    seen = {}

    def fake(items, process, work, mode="layers", supports=False, **_):
        seen["supports"] = supports
        work.mkdir(parents=True, exist_ok=True)
        shutil.copy(items[0][1], work / "result.3mf")
        with zipfile.ZipFile(work / "result.3mf", "a") as z:
            z.writestr("Metadata/combined.txt", "s")
        return work / "result.3mf"
    monkeypatch.setattr(api, "build_combined", fake)
    monkeypatch.setattr(api, "designer_overrides", lambda path: {"supports": True})
    mid = _add(c, tmp, "Gun.3mf", plates=[[1], [2]])
    r = c.post("/api/library/combine", json={"items": [{"model_id": mid, "plate": 1}, {"model_id": mid, "plate": 2}], "process": "P"})
    assert r.status_code == 200 and seen["supports"] is True


def test_sources_still_slicing_show_progress_and_are_not_queued_twice(env, monkeypatch):  # noqa: F811
    app, c, tmp = env

    def fake(items, process, work, mode="layers", supports=False, **_):
        work.mkdir(parents=True, exist_ok=True)
        shutil.copy(items[0][1], work / "result.3mf")
        with zipfile.ZipFile(work / "result.3mf", "a") as z:
            z.writestr("Metadata/combined.txt", "p")
        return work / "result.3mf"
    monkeypatch.setattr(api, "build_combined", fake)
    monkeypatch.setattr(api, "designer_overrides", lambda path: {})
    mid = _add(c, tmp, "Prog.3mf", plates=[[1], [2]])
    combined = c.post("/api/library/combine", json={"items": [{"model_id": mid, "plate": 1}, {"model_id": mid, "plate": 2}],
                                                    "process": "P"}).json()["model"]["id"]
    running = app.state.library.create_slice(mid, 1, {})
    app.state.library.update_slice(running["id"], status="running")
    monkeypatch.setattr(app.state.slicer, "live", lambda sid: {"stage": "slicing", "progress": 0.4, "eta_s": 30, "queue_pos": None}
                        if sid == running["id"] else None)
    src = c.get(f"/api/library/models/{combined}/combined").json()["sources"]
    assert src[0]["busy"] == {"progress": 0.4, "queue_pos": None} and src[1]["busy"] is None
    sent = []
    monkeypatch.setattr(app.state.slicer, "submit", lambda model_id, req: sent.append(req.plate) or {"id": "x"})
    assert c.post(f"/api/library/models/{combined}/combined/slice-sources").json() == {"queued": 1}
    assert sent == [2]                                                 # plate 1 is already slicing


def test_a_failed_source_slice_is_reported_and_retried_with_arrange(env, monkeypatch):  # noqa: F811
    app, c, tmp = env

    def fake(items, process, work, mode="layers", supports=False, **_):
        work.mkdir(parents=True, exist_ok=True)
        shutil.copy(items[0][1], work / "result.3mf")
        with zipfile.ZipFile(work / "result.3mf", "a") as z:
            z.writestr("Metadata/combined.txt", "f")
        return work / "result.3mf"
    monkeypatch.setattr(api, "build_combined", fake)
    monkeypatch.setattr(api, "designer_overrides", lambda path: {})
    mid = _add(c, tmp, "Tight.3mf", plates=[[1], [2]])
    combined = c.post("/api/library/combine", json={"items": [{"model_id": mid, "plate": 1}, {"model_id": mid, "plate": 2}],
                                                    "process": "P"}).json()["model"]["id"]
    bad = app.state.library.create_slice(mid, 1, {})
    app.state.library.update_slice(bad["id"], status="failed", error="slice failed (exit 1): Striker and Barrel are too close together")
    src = c.get(f"/api/library/models/{combined}/combined").json()["sources"]
    assert src[0]["failed"] == "Striker and Barrel are too close together" and src[0]["busy"] is None
    assert src[1]["failed"] is None
    sent = []
    monkeypatch.setattr(app.state.slicer, "submit", lambda model_id, req: sent.append((req.plate, req.arrange)) or {"id": "x"})
    assert c.post(f"/api/library/models/{combined}/combined/slice-sources").json() == {"queued": 2}
    assert sent == [(1, True), (2, True)]   # only for the comparison: room between parts, as Arrange does


def test_combine_again_makes_a_second_model_the_same_way(env, monkeypatch):  # noqa: F811
    app, c, tmp = env
    seen = []

    def fake(items, process, work, mode="layers", supports=False, **_):
        seen.append(([(r["id"], n) for r, _s, _i, n in items], process, mode))
        work.mkdir(parents=True, exist_ok=True)
        shutil.copy(items[0][1], work / "result.3mf")
        with zipfile.ZipFile(work / "result.3mf", "a") as z:
            z.writestr("Metadata/combined.txt", str(len(seen)))
        return work / "result.3mf"
    monkeypatch.setattr(api, "build_combined", fake)
    monkeypatch.setattr(api, "designer_overrides", lambda path: {})
    mid = _add(c, tmp, "Head.3mf", plates=[[1], [2]])
    assert c.get(f"/api/library/models/{mid}").json()["combined"] is False
    assert c.post(f"/api/library/models/{mid}/combined/again").status_code == 404
    old = c.post("/api/library/combine", json={"items": [{"model_id": mid, "plate": 1}, {"model_id": mid, "plate": 2}],
                                               "process": "0.16 Display – PrintEase", "mode": "object"}).json()["model"]
    assert c.get(f"/api/library/models/{old['id']}").json()["combined"] is True
    r = c.post(f"/api/library/models/{old['id']}/combined/again")
    assert r.status_code == 200, r.text
    new = r.json()["model"]
    assert seen[1] == seen[0] == ([(mid, 1), (mid, 2)], "0.16 Display – PrintEase", "object")
    assert new["id"] != old["id"] and new["name"] == "Head – combined (rebuilt)"
    assert new["suggested"]["overrides"]["print_sequence"] == "by object"
    assert c.get(f"/api/library/models/{old['id']}").status_code == 200          # the old one stays
    again = c.post(f"/api/library/models/{new['id']}/combined/again").json()["model"]
    assert again["name"] == "Head – combined (rebuilt)"                       # not "(rebuilt) (rebuilt)"
    c.delete(f"/api/library/models/{mid}")
    r = c.post(f"/api/library/models/{old['id']}/combined/again")
    assert r.status_code == 409 and "Head" in r.json()["detail"]


def test_marks_routes(env):  # noqa: F811
    from painted import tee_3mf
    app, c, tmp = env

    def add(name, **kw):
        p = tee_3mf(tmp / name, **kw)
        mid = c.post("/api/library/upload", files={"file": (name, p.read_bytes())}).json()["model"]["id"]
        for _ in range(100):
            if c.get(f"/api/library/models/{mid}").json()["status"] == "ready":
                break
            time.sleep(0.02)
        return mid
    marked, plain = add("a.3mf"), add("b.3mf", paint=None)
    for tail in ("plates/1/marks", "flat/marks"):
        r = c.get(f"/api/library/models/{marked}/{tail}")
        assert r.status_code == 200 and r.content[:2] == b"\x1f\x8b"
        assert c.get(f"/api/library/models/{plain}/{tail}").status_code == 404
    assert c.get(f"/api/library/models/{marked}/plates/9/marks").status_code == 404


def test_combine_again_is_remembered_while_it_runs_and_after(env, monkeypatch):  # noqa: F811
    import threading
    app, c, tmp = env
    hold, started, runs = threading.Event(), threading.Event(), []

    def fake(items, process, work, mode="layers", supports=False, **_):
        runs.append(1)
        if len(runs) == 2:
            started.set()
            assert hold.wait(20)
        if len(runs) == 3:
            raise CombineError("Does not fit")
        work.mkdir(parents=True, exist_ok=True)
        shutil.copy(items[0][1], work / "result.3mf")
        with zipfile.ZipFile(work / "result.3mf", "a") as z:
            z.writestr("Metadata/combined.txt", str(len(runs)))
        return work / "result.3mf"
    monkeypatch.setattr(api, "build_combined", fake)
    monkeypatch.setattr(api, "designer_overrides", lambda path: {})
    mid = _add(c, tmp, "Head.3mf", plates=[[1], [2]])
    old = c.post("/api/library/combine", json={"items": [{"model_id": mid, "plate": 1}, {"model_id": mid, "plate": 2}],
                                               "process": "P"}).json()["model"]["id"]
    url = f"/api/library/models/{old}"
    assert c.get(url).json()["rebuild"] is None
    got = []
    t = threading.Thread(target=lambda: got.append(c.post(f"{url}/combined/again")))
    t.start()
    try:
        assert started.wait(20)
        assert c.get(url).json()["rebuild"] == {"busy": True, "model_id": None, "error": None}
        assert c.post(f"{url}/combined/again").status_code == 409      # a second tap does not make a second copy
    finally:
        hold.set()
        t.join(20)
    new = got[0].json()["model"]["id"]
    assert len(runs) == 2 and c.get(url).json()["rebuild"] == {"busy": False, "model_id": new, "error": None}
    c.delete(f"/api/library/models/{new}")
    assert c.get(url).json()["rebuild"] is None                       # nothing to open any more
    assert c.post(f"{url}/combined/again").status_code == 422
    assert c.get(url).json()["rebuild"] == {"busy": False, "model_id": None, "error": "Does not fit"}


def test_a_combined_model_is_complete_as_soon_as_it_is_ready(env, monkeypatch):  # noqa: F811
    app, c, tmp = env

    def fake(items, process, work, mode="layers", supports=False, **_):
        work.mkdir(parents=True, exist_ok=True)
        shutil.copy(items[0][1], work / "result.3mf")
        with zipfile.ZipFile(work / "result.3mf", "a") as z:
            z.writestr("Metadata/combined.txt", "x")
        return work / "result.3mf"
    order = []
    small, add = api.has_small_part, app.state.library.add
    monkeypatch.setattr(api, "build_combined", fake)
    monkeypatch.setattr(api, "has_small_part", lambda items: order.append("small") or small(items))
    mid = _add(c, tmp, "Head.3mf", plates=[[1], [2]])

    async def watched(*a, **kw):
        order.append("add")
        return await add(*a, **kw)
    monkeypatch.setattr(app.state.library, "add", watched)
    assert c.post("/api/library/combine", json={"items": [{"model_id": mid, "plate": 1}, {"model_id": mid, "plate": 2}],
                                                "process": "P"}).status_code == 200
    assert order == ["small", "add"]       # no slow step left once the model shows as ready


def test_combines_running_and_waiting_are_listed(env, monkeypatch):  # noqa: F811
    import threading
    app, c, tmp = env
    hold, started = threading.Event(), threading.Event()

    def fake(items, process, work, mode="layers", supports=False, **_):
        started.set()
        assert hold.wait(20)
        raise CombineError("Does not fit")
    monkeypatch.setattr(api, "build_combined", fake)
    mid = _add(c, tmp, "Head.3mf", plates=[[1], [2]])
    url, body = "/api/library/combining", {"items": [{"model_id": mid, "plate": 1}, {"model_id": mid, "plate": 2}], "process": "P"}
    assert c.get(url).json() == []
    got = []
    ts = [threading.Thread(target=lambda: got.append(c.post("/api/library/combine", json=body).status_code)) for _ in range(2)]
    try:
        ts[0].start()
        assert started.wait(20)
        ts[1].start()
        for _ in range(200):
            jobs = c.get(url).json()
            if len(jobs) == 2:
                break
            time.sleep(0.02)
        assert [(j["name"], j["running"], j["plates"], j["model_id"], j["plate"]) for j in jobs] == [
            ("Head – combined", True, 2, mid, 1), ("Head – combined", False, 2, mid, 1)]
        assert len({j["id"] for j in jobs}) == 2
    finally:
        hold.set()
        for t in ts:
            t.join(20)
    assert got == [422, 422] and c.get(url).json() == []        # a failed one does not stay in the list
