from dataclasses import replace

from printhub.cc2.state import PrinterState
from printhub.db import open_db
from printhub.telemetry import TelemetryRecorder

from fakes import IDLE, PRINTING
from test_api_slices import env  # noqa: F401  (env is a fixture)


def rec(tmp_path):
    return TelemetryRecorder(open_db(tmp_path / "t.db"))


def count(r):
    return r.db.execute("select count(*) from telemetry").fetchone()[0]


def test_samples_throttled_to_one_per_interval(tmp_path):
    r = rec(tmp_path)
    assert r.sample(PRINTING, 1000) is True
    assert r.sample(PRINTING, 1009) is False  # while printing: every 10 s
    assert r.sample(PRINTING, 1010) is True
    assert r.sample(replace(PRINTING, state="idle"), 1029) is False  # otherwise every 30 s
    assert r.sample(replace(PRINTING, state="idle"), 1040) is True
    assert count(r) == 3
    row = r.db.execute("select ts, nozzle, progress, state from telemetry order by ts limit 1").fetchone()
    assert tuple(row) == (1000, 24.5, 12, "printing")


def test_offline_not_stored(tmp_path):
    r = rec(tmp_path)
    assert r.sample(PrinterState.offline(), 1000) is False
    assert count(r) == 0
    assert r.sample(IDLE, 1001) is True


def test_old_rows_pruned_at_most_hourly(tmp_path):
    r = rec(tmp_path)
    day = 24 * 3600
    r.sample(IDLE, 1000)
    r.sample(IDLE, 1000 + day + 100)  # first prune check passes; the 1000 row is > 24 h old
    assert [x[0] for x in r.db.execute("select ts from telemetry order by ts")] == [1000 + day + 100]
    r.db.execute("insert into telemetry (ts, state) values (?, 'idle')", (5,))
    r.sample(IDLE, 1000 + day + 200)  # within the hour: no prune
    assert count(r) == 3
    r.sample(IDLE, 1000 + day + 100 + 3700)  # an hour later: pruned
    assert 5 not in [x[0] for x in r.db.execute("select ts from telemetry")]


def test_route_returns_columns(env):
    app, c, tmp = env
    import time
    now = int(time.time())
    db = app.state.db
    db.execute("delete from telemetry")  # the live recorder already stored the initial state
    db.execute("insert into telemetry values (?,?,?,?,?,?,?,?,?)", (now - 20 * 3600, 20, 0, 20, 0, None, 0, 0, "idle"))
    db.execute("insert into telemetry values (?,?,?,?,?,?,?,?,?)", (now - 3600, 200, 210, 60, 60, 30, 40, 7, "printing"))
    db.execute("insert into telemetry values (?,?,?,?,?,?,?,?,?)", (now - 60, 205, 210, 61, 60, None, 41, 8, "printing"))
    body = c.get("/api/telemetry?hours=2").json()
    assert body["t"] == [now - 3600, now - 60]
    assert body["nozzle"] == [200, 205] and body["chamber"] == [30, None]
    assert body["progress"] == [40, 41] and body["layer"] == [7, 8]
    assert set(body) == {"t", "nozzle", "nozzle_target", "bed", "bed_target", "chamber", "progress", "layer"}
    assert len(c.get("/api/telemetry").json()["t"]) == 2  # default 12 h
    assert len(c.get("/api/telemetry?hours=24").json()["t"]) == 3
    assert c.get("/api/telemetry?hours=0").status_code == 422
    assert c.get("/api/telemetry?hours=25").status_code == 422


def test_route_needs_session(env):
    app, c, tmp = env
    c.cookies.clear()
    assert c.get("/api/telemetry").status_code in (401, 403)


def test_run_records_states_from_the_link(env):
    app, c, tmp = env
    import asyncio
    app.state.telemetry.every_s = app.state.telemetry.active_every_s = 0  # the lifespan task is running against FakeLink
    app.state.link.push(replace(PRINTING, nozzle_c=111.0))

    async def wait():
        for _ in range(100):
            if app.state.db.execute("select count(*) from telemetry where nozzle = 111").fetchone()[0]:
                return True
            await asyncio.sleep(0.02)
        return False

    assert c.portal.call(wait)


def test_run_samples_on_a_timer_without_state_changes(tmp_path, monkeypatch):
    import asyncio
    import itertools
    import printhub.telemetry as tm
    ticks = itertools.count(1000)
    monkeypatch.setattr(tm.time, "time", lambda: float(next(ticks)))  # distinct second per call
    r = TelemetryRecorder(open_db(tmp_path / "t2.db"), every_s=0.05)
    calls = []
    orig = r.sample

    def spy(s, now):
        calls.append(now)
        if len(calls) == 2:
            raise RuntimeError("boom")  # must not stop the loop
        return orig(s, now)

    r.sample = spy

    class Link:
        state = IDLE

        def subscribe(self):
            q = asyncio.Queue()
            q.put_nowait(IDLE)
            return q

        def unsubscribe(self, q):
            pass

    async def go():
        t = asyncio.create_task(r.run(Link()))
        await asyncio.sleep(0.5)
        t.cancel()

    asyncio.run(go())
    assert len(calls) >= 4
    assert count(r) >= 3  # the failed attempt did not stop later ones; each landed on its own ts


def test_offline_link_is_not_polled_in_a_spin(tmp_path):
    import asyncio
    r = TelemetryRecorder(open_db(tmp_path / "t3.db"), every_s=0.05)
    calls = []
    r.sample = lambda s, now: calls.append(now) or False

    class Link:
        state = PrinterState.offline()

        def subscribe(self):
            return asyncio.Queue()

        def unsubscribe(self, q):
            pass

    async def go():
        t = asyncio.create_task(r.run(Link()))
        await asyncio.sleep(0.3)
        t.cancel()

    asyncio.run(go())
    assert 2 <= len(calls) <= 10
