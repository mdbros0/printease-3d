import asyncio
import gzip
import threading
import time
from pathlib import Path

import pytest

from orcaslicer_mcp import orca
from printhub.cc2.state import Slot
from printhub.db import open_db
from printhub.library.slicing import SliceRequest, ToolPlan
from printhub.library.store import Library
from printhub.library.threemf import Filament, ModelInfo, Plate
from printhub.library.worker import SliceFailed, SliceWorker, run_slice

INFO = ModelInfo("bambu", "x", [Filament(1, "#FF0000", "PLA"), Filament(2, "#00FF00", "PLA")],
                 [Plate(1, "p", ["a"], [1, 2], [], None)], True)
REQ = SliceRequest(1, "P", {}, {1: 0, 2: 1})
def req_n(n):  # distinct requests, so none is mistaken for a repeat of another
    return SliceRequest(1, f"P{n}", {}, {1: 0, 2: 1})


PLAN2 = ToolPlan({1: 1, 2: 2}, [0, 1], ["f1", "f2"], ["#FF0000", "#00FF00"], {1, 2}, {})
PLAN1 = ToolPlan({1: 1, 2: 1}, [0], ["f1"], ["#FF0000"], {1}, {0: [1, 2]})


def fake_result(d: Path, per_tool="1.0, 2.0"):
    d.mkdir(parents=True, exist_ok=True)
    g = d / "plate_1.gcode"
    g.write_text(";LAYER_CHANGE\nG1 X1\nT1\n")
    return {"gcode": str(g), "filament_g_per_tool": [float(x) for x in per_tool.split(",")],
            "estimated_time": "1h", "filament_g": "3", "layers": "10", "tool_changes": 4}


@pytest.fixture
def src(tmp_path):
    from threemf_build import Obj, Part, build_3mf
    return build_3mf(tmp_path / "s.3mf", [Obj(1, "box", 1, [Part(1)])], filaments=["#FF0000", "#00FF00"])


def test_run_slice_retries_with_arrange_when_outside_plate(tmp_path, monkeypatch, src):
    calls = []

    def fake(models, ids, *a, arrange, plate, **kw):
        calls.append(arrange)
        if not arrange:
            raise orca.OrcaError("slice failed: object partly inside, can not be sliced")
        return fake_result(tmp_path / "out")

    monkeypatch.setattr(orca, "slice_multicolor", fake)
    r = run_slice(src, INFO, REQ, PLAN2, tmp_path / "out")
    assert calls == [False, True] and r["layout_changed"]
    assert not (tmp_path / "out" / "preview.gcode.gz").exists()


def test_run_slice_arranges_straight_away_when_asked(tmp_path, monkeypatch, src):
    calls = []

    def fake(models, ids, *a, arrange, plate, **kw):
        calls.append(arrange)
        return fake_result(tmp_path / "out")

    monkeypatch.setattr(orca, "slice_multicolor", fake)
    req = SliceRequest(1, "P", {}, {1: 0, 2: 1}, arrange=True)
    r = run_slice(src, INFO, req, PLAN2, tmp_path / "out")
    assert calls == [True] and r["layout_changed"]


def test_slice_request_arrange_must_be_boolean():
    assert SliceRequest.from_json({"arrange": True}).arrange is True
    assert SliceRequest.from_json({}).arrange is False
    with pytest.raises(ValueError, match="arrange"):
        SliceRequest.from_json({"arrange": "yes"})


def test_run_slice_detects_lost_painting(tmp_path, monkeypatch, src):
    monkeypatch.setattr(orca, "slice_multicolor", lambda *a, **k: fake_result(tmp_path / "out", "5.0, 0.0"))
    with pytest.raises(SliceFailed, match="painting was lost"):
        run_slice(src, INFO, REQ, PLAN2, tmp_path / "out")


def test_merged_slice_expects_fewer_tools(tmp_path, monkeypatch, src):
    monkeypatch.setattr(orca, "slice_multicolor", lambda *a, **k: fake_result(tmp_path / "out", "7.0"))
    r = run_slice(src, INFO, REQ, PLAN1, tmp_path / "out")
    assert r["filament_g_per_tool"] == [7.0] and not r["layout_changed"]
    assert r["tool_changes"] == 3  # fake_result counts 4 T lines, the first is the start tool


def test_orca_error_becomes_slice_failed(tmp_path, monkeypatch, src):
    def boom(*a, **k):
        raise orca.OrcaError("bad profile")
    monkeypatch.setattr(orca, "slice_multicolor", boom)
    with pytest.raises(SliceFailed, match="bad profile"):
        run_slice(src, INFO, REQ, PLAN2, tmp_path / "out")


def _setup(tmp_path, runner):
    from threemf_build import Obj, Part, build_3mf
    db = open_db(tmp_path / "db.sqlite")
    lib = Library(db, tmp_path / "lib")
    mid = "0123456789ab"
    (tmp_path / "lib" / mid).mkdir(parents=True)
    build_3mf(tmp_path / "lib" / mid / "source.3mf", [Obj(1, "box", 1, [Part(1)])], filaments=["#FF0000", "#00FF00"])
    import json
    db.execute("insert into models (id,name,source,sha256,ext,created,status,info_json) values "
               "(?,?,?,?,?,?,?,?)", (mid, "m", "phone", "h", "3mf", "now", "ready", json.dumps(INFO.to_json())))
    canvas = [Slot(0, 0, "PLA", "PLA", "#FF0000", 1), Slot(0, 1, "PLA", "PLA", "#00FF00", 1)]
    import printhub.library.worker as w
    return lib, mid, SliceWorker(lib, lambda: canvas, runner)


def _wait(lib, ids, timeout=5):
    async def go():
        end = time.time() + timeout
        while time.time() < end:
            if all(lib.get_slice(i)["status"] in ("done", "failed", "cancelled") for i in ids):
                return
            await asyncio.sleep(0.01)
    return go()


@pytest.fixture(autouse=True)
def plan_stub(monkeypatch):
    import printhub.library.worker as w
    monkeypatch.setattr(w, "plan_tools", lambda info, plate, slots, canvas, *a, **k: PLAN2)


def test_worker_runs_one_at_a_time_and_records_stats(tmp_path):
    active, peak = [0], [0]
    lock = threading.Lock()

    def runner(source, info, req, plan, outdir, report, **kw):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        return {"gcode": "g", "estimated_time": "1h", "filament_g": "3",
                "filament_g_per_tool": [1.0, 2.0], "layers": "5", "tool_changes": 3, "layout_changed": True}

    lib, mid, worker = _setup(tmp_path, runner)

    async def main():
        await worker.start()
        a = worker.submit(mid, REQ)
        b = worker.submit(mid, req_n(2))
        assert a["status"] == "queued"
        await _wait(lib, [a["id"], b["id"]])
        await worker.stop()
        return a, b

    a, b = asyncio.run(main())
    assert peak[0] == 1
    for s in (a, b):
        row = lib.get_slice(s["id"])
        assert row["status"] == "done" and row["stats"]["tool_changes"] == 3
        assert row["tool_trays"] == [0, 1] and row["layout_changed"] and row["finished"]
        assert row["settings"]["filaments"] == ["f1", "f2"] and row["settings"]["colours"] == ["#FF0000", "#00FF00"]
        assert "merged" in row["settings"]


def test_worker_marks_failure(tmp_path):
    def runner(*a, **k):
        raise SliceFailed("x")

    lib, mid, worker = _setup(tmp_path, runner)

    async def main():
        await worker.start()
        a = worker.submit(mid, REQ)
        await _wait(lib, [a["id"]])
        await worker.stop()
        return a

    a = asyncio.run(main())
    row = lib.get_slice(a["id"])
    assert row["status"] == "failed" and row["error"] == "x"


def test_submit_rejects_unknown_plate(tmp_path):
    lib, mid, worker = _setup(tmp_path, lambda *a, **k: {})

    async def main():
        await worker.start()
        try:
            worker.submit(mid, SliceRequest(9, "P", {}, {}))
        finally:
            await worker.stop()

    with pytest.raises(ValueError, match="plate"):
        asyncio.run(main())


def test_timeout_and_damaged_file_become_slice_failed(tmp_path, monkeypatch, src):
    import subprocess
    import zipfile

    def timeout(*a, **k):
        raise subprocess.TimeoutExpired("orca", 900)
    monkeypatch.setattr(orca, "slice_multicolor", timeout)
    with pytest.raises(SliceFailed, match="longer than 15 min"):
        run_slice(src, INFO, REQ, PLAN2, tmp_path / "out")

    def bad(*a, **k):
        raise zipfile.BadZipFile("x")
    import printhub.library.worker as w
    monkeypatch.setattr(w, "strip_3mf", bad)
    with pytest.raises(SliceFailed, match="damaged"):
        run_slice(src, INFO, REQ, PLAN2, tmp_path / "out")


def test_missing_stats_is_not_reported_as_lost_painting(tmp_path, monkeypatch, src):
    def nostats(*a, **k):
        r = fake_result(tmp_path / "out")
        r["filament_g_per_tool"] = []
        return r
    monkeypatch.setattr(orca, "slice_multicolor", nostats)
    with pytest.raises(SliceFailed, match="no filament use"):
        run_slice(src, INFO, REQ, PLAN2, tmp_path / "out")


def test_submit_from_a_thread_wakes_the_consumer(tmp_path):
    def runner(*a, **k):
        return {"gcode": "g", "filament_g_per_tool": [1.0, 1.0], "tool_changes": 1}

    lib, mid, worker = _setup(tmp_path, runner)

    async def main():
        await worker.start()
        a = await asyncio.to_thread(worker.submit, mid, REQ)
        await _wait(lib, [a["id"]])
        await worker.stop()
        return a

    a = asyncio.run(main())
    assert lib.get_slice(a["id"])["status"] == "done"


# ---- live stages, ETA, cancel
def _wait_for(cond, timeout=5):
    async def go():
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            await asyncio.sleep(0.01)
        return False
    return go()


class FakeProc:
    def __init__(self):
        self.killed = 0

    def kill(self):
        self.killed += 1


def test_parse_progress():
    from printhub.library.worker import parse_progress
    assert parse_progress("x default_status_callback: percent=5, warning_step=-1, message=Slicing mesh", None) == 0.05
    assert parse_progress("percent=75, message=Optimizing toolpath sequence", 100) == 0.75
    assert parse_progress("percent=80, message=Generating G-code: layer 50", 100) == pytest.approx(0.895)
    assert parse_progress("percent=80, message=Generating G-code: layer 50", None) == 0.80
    assert parse_progress("percent=80, message=Generating G-code: layer 900", 100) == 0.99
    assert parse_progress("nothing here", 100) is None


def test_live_reports_stages(tmp_path):
    seen, gates = {}, {s: threading.Event() for s in ("preparing", "slicing", "checking", "preview")}
    resume = threading.Event()
    box = {}

    def runner(source, info, req, plan, outdir, report, on_proc=None, on_line=None):
        for stage in ("preparing", "slicing", "checking", "preview"):
            report(stage, None)
            if stage == "slicing":
                on_line("default_status_callback: percent=40, warning_step=-1, message=Slicing")
            gates[stage].set()
            resume.wait(5)
            resume.clear()
        return {"gcode": "g", "filament_g_per_tool": [1.0, 1.0], "tool_changes": 1}

    lib, mid, worker = _setup(tmp_path, runner)

    async def main():
        await worker.start()
        a = worker.submit(mid, REQ)
        sid = a["id"]
        assert worker.live(sid)["stage"] in ("queued", "preparing")
        for stage in gates:
            assert await _wait_for(gates[stage].is_set)
            seen[stage] = worker.live(sid)
            resume.set()
        await _wait(lib, [sid])
        box["after"] = worker.live(sid)
        await worker.stop()

    asyncio.run(main())
    assert [seen[s]["stage"] for s in gates] == list(gates)
    assert seen["slicing"]["progress"] == 0.4 and seen["slicing"]["queue_pos"] is None
    assert seen["checking"]["progress"] == 0.99
    assert box["after"] is None  # finished slices have no live state


def test_queue_position(tmp_path):
    release = threading.Event()

    def runner(*a, **k):
        release.wait(5)
        return {"gcode": "g", "filament_g_per_tool": [1.0, 1.0], "tool_changes": 1}

    lib, mid, worker = _setup(tmp_path, runner)

    async def main():
        await worker.start()
        a, b, c = (worker.submit(mid, req_n(i)) for i in range(3))
        assert await _wait_for(lambda: worker.live(a["id"])["stage"] == "preparing")
        pos = [worker.live(x["id"])["queue_pos"] for x in (a, b, c)]
        release.set()
        await _wait(lib, [a["id"], b["id"], c["id"]])
        await worker.stop()
        return pos

    assert asyncio.run(main()) == [None, 1, 2]


def test_eta_from_history(tmp_path):
    now = [100.0]

    def runner(source, info, req, plan, outdir, report, **k):
        report("slicing", None)
        box["live"] = worker.live(box["sid"])
        now[0] += 5
        box["later"] = worker.live(box["sid"])
        return {"gcode": "g", "filament_g_per_tool": [1.0, 1.0], "tool_changes": 1}

    box = {}
    lib, mid, worker = _setup(tmp_path, runner)
    worker.clock = lambda: now[0]
    for d in (10, 20):
        s = lib.create_slice(mid, 1, {})
        lib.update_slice(s["id"], status="done", stats={"duration_s": d})

    async def main():
        await worker.start()
        a = worker.submit(mid, REQ)
        box["sid"] = a["id"]
        await _wait(lib, [a["id"]])
        await worker.stop()

    asyncio.run(main())
    assert box["live"]["eta_s"] == 15 and box["live"]["progress"] == 0.0
    assert box["later"]["eta_s"] == 10 and box["later"]["progress"] == pytest.approx(5 / 15, abs=1e-3)


def test_eta_defaults_to_thirty_seconds(tmp_path):
    lib, mid, worker = _setup(tmp_path, lambda *a, **k: {})
    assert worker._expected(mid) == 30.0


def test_cancel_queued(tmp_path):
    release = threading.Event()
    ran = []

    def runner(source, info, req, plan, outdir, report, **k):
        ran.append(outdir.name)
        release.wait(5)
        return {"gcode": "g", "filament_g_per_tool": [1.0, 1.0], "tool_changes": 1}

    lib, mid, worker = _setup(tmp_path, runner)

    async def main():
        await worker.start()
        a, b = worker.submit(mid, REQ), worker.submit(mid, req_n(2))
        assert await _wait_for(lambda: len(ran) == 1)
        assert worker.cancel(b["id"]) is True
        assert worker.cancel(b["id"]) is False
        assert worker.live(b["id"]) is None
        release.set()
        await _wait(lib, [a["id"]])
        await asyncio.sleep(0.1)
        await worker.stop()
        return a, b

    a, b = asyncio.run(main())
    row = lib.get_slice(b["id"])
    assert row["status"] == "cancelled" and row["error"] == "Cancelled" and row["finished"]
    assert lib.get_slice(a["id"])["status"] == "done" and len(ran) == 1


def test_cancel_running_then_next_runs(tmp_path):
    proc, release, started = FakeProc(), threading.Event(), threading.Event()
    calls = []

    def runner(source, info, req, plan, outdir, report, on_proc=None, on_line=None):
        calls.append(1)
        if len(calls) == 1:
            on_proc(proc)
            started.set()
            release.wait(5)
            raise SliceFailed("slice failed (exit 1): killed")
        return {"gcode": "g", "filament_g_per_tool": [1.0, 1.0], "tool_changes": 1}

    lib, mid, worker = _setup(tmp_path, runner)
    worker.killer = lambda p: (p.kill(), release.set())

    async def main():
        await worker.start()
        a, b = worker.submit(mid, REQ), worker.submit(mid, req_n(2))
        assert await _wait_for(started.is_set)
        assert worker.cancel(a["id"]) is True
        await _wait(lib, [a["id"], b["id"]])
        await worker.stop()
        return a, b

    a, b = asyncio.run(main())
    assert proc.killed == 1
    ra = lib.get_slice(a["id"])
    assert ra["status"] == "cancelled" and ra["error"] == "Cancelled"
    assert lib.get_slice(b["id"])["status"] == "done"


def test_stop_cancels_running(tmp_path):
    proc, release, started = FakeProc(), threading.Event(), threading.Event()

    def runner(source, info, req, plan, outdir, report, on_proc=None, on_line=None):
        on_proc(proc)
        started.set()
        release.wait(5)
        raise SliceFailed("killed")

    lib, mid, worker = _setup(tmp_path, runner)
    worker.killer = lambda p: (p.kill(), release.set())

    async def main():
        await worker.start()
        a = worker.submit(mid, REQ)
        assert await _wait_for(started.is_set)
        await worker.stop()
        return a

    a = asyncio.run(main())
    assert proc.killed == 1
    assert lib.get_slice(a["id"])["status"] == "cancelled"


def test_cancel_before_process_starts_kills_it_on_arrival(tmp_path):
    proc, gate = FakeProc(), threading.Event()

    def runner(source, info, req, plan, outdir, report, on_proc=None, on_line=None):
        gate.wait(5)
        on_proc(proc)
        raise SliceFailed("killed")

    lib, mid, worker = _setup(tmp_path, runner)

    async def main():
        await worker.start()
        a = worker.submit(mid, REQ)
        assert await _wait_for(lambda: worker.live(a["id"])["stage"] == "preparing")
        worker.killer = lambda p: p.kill()
        worker.cancel(a["id"])
        gate.set()
        await _wait(lib, [a["id"]])
        await asyncio.sleep(0.1)
        await worker.stop()

    asyncio.run(main())
    assert proc.killed == 1


def test_run_slice_reports_stages_for_both_attempts(tmp_path, monkeypatch, src):
    stages = []

    def fake(models, ids, *a, arrange, plate, **kw):
        if not arrange:
            raise orca.OrcaError("slice failed: object partly inside, can not be sliced")
        return fake_result(tmp_path / "out")

    monkeypatch.setattr(orca, "slice_multicolor", fake)
    run_slice(src, INFO, REQ, PLAN2, tmp_path / "out", lambda st, p=None: stages.append(st))
    assert stages == ["preparing", "slicing", "slicing", "checking", "preview"]


def test_run_slice_asks_for_debug_log_only_with_callbacks(tmp_path, monkeypatch, src):
    got = []

    def fake(models, ids, *a, arrange, plate, on_start=None, on_line=None, **kw):
        got.append((on_start, on_line))
        return fake_result(tmp_path / "out")

    monkeypatch.setattr(orca, "slice_multicolor", fake)
    run_slice(src, INFO, REQ, PLAN2, tmp_path / "out")
    assert got == [(None, None)]


def test_retry_still_happens_when_partly_inside_line_is_buried(tmp_path, monkeypatch, src):
    """Progress mode trims the failure text; outside-plate detection must read the full logs."""
    calls = []

    def fake_run_cli(argv, cwd, timeout, on_start=None, on_line=None):
        import subprocess
        calls.append("--arrange" in argv)
        if "--arrange" not in argv:
            (cwd / "00000.log").write_text("object partly inside the bed\n" + "debug noise line\n" * 5000)
            return subprocess.CompletedProcess(argv, 1, "", "")
        (cwd / "plate_1.gcode").write_text("; total filament used [g] = 3.0\n; filament used [g] = 1.0, 2.0\n"
                                           "; flush_volumes_matrix = 0,0,0,0\nT1\n")
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(orca, "find_exe", lambda: Path("orca-slicer"))
    monkeypatch.setattr(orca, "_run_cli", fake_run_cli)
    monkeypatch.setattr(orca, "resolve_profile", lambda *a, **k: {"name": "x"})
    monkeypatch.setattr(orca, "profiles_root", lambda exe: tmp_path)
    monkeypatch.setattr(orca, "_check_applied", lambda *a: None)
    monkeypatch.setattr(orca, "gcode_stats", lambda p: {"filament_g_per_tool": [1.0, 2.0]})
    monkeypatch.setattr("printhub.library.worker.to_orca", lambda o, p, *a: {})
    r = run_slice(src, INFO, REQ, PLAN2, tmp_path / "out", lambda s, p=None: None, on_line=lambda l: None)
    assert calls == [False, True] and r["layout_changed"]


def test_progress_never_goes_backwards(tmp_path):
    lib, mid, worker = _setup(tmp_path, lambda *a, **k: {})
    from printhub.library.worker import _Live
    worker._live["s"] = _Live()
    worker._report("s", "slicing")
    for line in ("percent=40", "percent=10"):
        worker._on_line("s", line)
    assert worker.live("s")["progress"] == 0.4


def test_same_slice_already_in_flight_is_returned_not_queued_again(tmp_path):
    release = threading.Event()

    def runner(source, info, req, plan, outdir, report, **k):
        release.wait(5)
        return {"gcode": "g", "filament_g_per_tool": [1.0, 1.0], "tool_changes": 1}

    lib, mid, worker = _setup(tmp_path, runner)

    async def main():
        await worker.start()
        a = worker.submit(mid, REQ)
        b = worker.submit(mid, REQ)  # e.g. Slice pressed while the background slice is still going
        assert b["id"] == a["id"]
        release.set()
        await _wait(lib, [a["id"]])
        await worker.stop()

    asyncio.run(main())


def test_a_too_tight_layout_is_sliced_again_with_arrange(tmp_path):
    # designer layouts made for another slicer can be too tight for OrcaSlicer's tree supports (the BB gun, Dec 17)
    calls = []

    def runner(source, info, req, plan, outdir, report, **kw):
        calls.append(req.arrange)
        if not req.arrange:
            raise SliceFailed("slice failed (exit -101): Striker and Barrel are too close together: their paths or supports collide.")
        return {"gcode": "g", "estimated_time": "1h", "filament_g": "3", "layers": "5", "tool_changes": 0, "layout_changed": True}

    lib, mid, worker = _setup(tmp_path, runner)

    async def main():
        await worker.start()
        a = worker.submit(mid, REQ)
        await _wait(lib, [a["id"]])
        await worker.stop()
        return a

    a = asyncio.run(main())
    row = lib.get_slice(a["id"])
    assert calls == [False, True]
    assert row["status"] == "done" and row["layout_changed"]
    assert row["stats"]["auto_arranged"] == "Striker and Barrel were too close together"


def test_other_failures_are_not_retried(tmp_path):
    calls = []

    def runner(source, info, req, plan, outdir, report, **kw):
        calls.append(req.arrange)
        raise SliceFailed("object partly outside the bed")

    lib, mid, worker = _setup(tmp_path, runner)

    async def main():
        await worker.start()
        a = worker.submit(mid, REQ)
        await _wait(lib, [a["id"]])
        await worker.stop()
        return a

    a = asyncio.run(main())
    assert calls == [False] and lib.get_slice(a["id"])["status"] == "failed"


def _box_stl(path, x, y, z):
    v = [(0, 0, 0), (x, 0, 0), (0, y, 0), (0, 0, z)]
    facets = "".join("facet normal 0 0 0\nouter loop\n" + "".join("vertex %f %f %f\n" % v[i] for i in f) + "endloop\nendfacet\n"
                     for f in ((0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)))
    path.write_text(f"solid b\n{facets}endsolid b\n")
    return path


@pytest.mark.parametrize("wrap", [False, True])
def test_a_model_bigger_than_the_printer_says_so_with_a_scale_that_fits(tmp_path, monkeypatch, wrap):
    from printhub.library import worker
    calls = []

    def fake(models, ids, *a, arrange, plate, **kw):
        calls.append(arrange)
        e = orca.OrcaError("slice failed (exit -50): nothing fits")
        e.outside_plate = True
        raise e
    monkeypatch.setattr(orca, "slice_multicolor", fake)
    src, info = _box_stl(tmp_path / "Hulk.stl", 100, 90, 300), INFO
    if wrap:
        src = worker.stl_to_3mf(src, tmp_path / "Hulk.3mf")
        info = worker.read_3mf(src)
    with pytest.raises(SliceFailed, match=r"too big for the printer: it is 100 × 90 × 300 mm.*256 × 256 × 256.*85%"):
        run_slice(src, info, REQ, PLAN2, tmp_path / "out")
    assert len(calls) == 1  # arranging again cannot help


def test_a_small_model_off_the_plate_is_arranged(tmp_path, monkeypatch, src):
    calls = []

    def fake(models, ids, *a, arrange, plate, **kw):
        calls.append(arrange)
        if not arrange:
            e = orca.OrcaError("slice failed (exit -50): nothing fits")
            e.outside_plate = True
            raise e
        return fake_result(tmp_path / "out")
    monkeypatch.setattr(orca, "slice_multicolor", fake)
    assert run_slice(src, INFO, REQ, PLAN2, tmp_path / "out")["layout_changed"] and calls == [False, True]
