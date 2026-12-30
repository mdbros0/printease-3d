"""FastAPI app factory. `uvicorn printhub.app:create_app --factory` (see __main__)."""

from __future__ import annotations

import os

from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import auth, backup, defaults, prusa_link, timelapse
import asyncio
import gzip
import mimetypes
import contextlib
import logging

from .api import auth as auth_routes, camera as camera_routes, share as share_routes, control, files, accounts as accounts_routes, browse as browse_routes, history as history_routes, library as library_routes, push as push_routes, settings as settings_routes, slices as slices_routes, objects as objects_routes, file_toolpath as file_toolpath_routes, spools as spools_routes, status, connection as connection_routes, telemetry as telemetry_routes, stats as stats_routes, maintenance as maintenance_routes, projects as projects_routes, queue as queue_routes, scheduled as scheduled_routes, ws
from .camera import Camera
from .cc2 import methods
from .cc2.http import PrinterHttp
from .config import Settings, load_settings
from .setup import tools
from .db import open_db
from .library.gcode_store import GcodeStore
from .library.costs import Costs
from .library.estimates import Estimates
from .library.maintenance import Maintenance
from .library.projects import Projects
from .library.queue import PrintQueue
from .library.scheduler import Scheduler
from .library.calibration import CalibrationLog
from .library.history import SNAPSHOT_KINDS, HistoryRecorder
from .library.spools import Spools
from .library.store import Library
from .library.worker import SliceWorker
from .errors import error_code
from .events import EventWatcher, link_print, queue_note
from .power_rules import power_block
from .api import power as power_routes
from .ha_bridge import EVENT_KINDS, HABridge
from .push import PushService
from .safety import Gate
from .share import Shares
from .share_server import create_share_app, serving
from .telemetry import TelemetryRecorder
from .codelog import CodeLogger

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"  # built web app (git-ignored)
mimetypes.add_type("application/manifest+json", ".webmanifest")  # PWA install needs the right type


GZIP_TYPES = ("text/", "application/javascript", "text/javascript", "application/json", "application/manifest+json",
              "image/svg+xml")


class GzipStaticFiles(StaticFiles):
    """StaticFiles that serves text assets gzipped to clients that accept it (the bundle is ~1 MB
    over wifi). Compressed once per file version and kept in memory; ranges and images pass through."""

    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self._gz: dict[tuple, bytes] = {}

    async def get_response(self, path: str, scope):
        resp = await super().get_response(path, scope)
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        if (not isinstance(resp, FileResponse) or resp.status_code != 200 or "gzip" not in headers.get("accept-encoding", "")
                or "range" in headers or not (resp.media_type or "").startswith(GZIP_TYPES)):
            return resp
        st = Path(resp.path).stat()
        key = (str(resp.path), st.st_mtime_ns, st.st_size)
        data = self._gz.get(key)
        if data is None:
            self._gz = {k: v for k, v in self._gz.items() if k[0] != key[0]}
            data = self._gz[key] = gzip.compress(Path(resp.path).read_bytes(), 9, mtime=0)
        out = Response(data, media_type=resp.media_type)
        for k in ("cache-control", "etag", "last-modified"):
            if k in resp.headers:
                out.headers[k] = resp.headers[k]
        out.headers["content-encoding"] = "gzip"
        out.headers["vary"] = "Accept-Encoding"
        return out


async def _warm_filaments() -> None:
    """Read the filament profiles and the own-PLA colours once at start so the setup page does not wait for them (best effort)."""
    try:
        from orcaslicer_mcp import orca
        from .api.library import _filament_profiles
        from .library.slicing import _preferred_colours
        await asyncio.to_thread(_filament_profiles)
        await asyncio.to_thread(lambda: _preferred_colours(orca.profiles_root(orca.find_exe())))
    except Exception:
        pass


def create_app(settings: Settings | None = None, link: Any = None, http: PrinterHttp | None = None,
               camera: Any = None, push: PushService | None = None,
               static_dir: Path | None = STATIC_DIR, serve_share: bool = False) -> FastAPI:
    settings = settings or load_settings()
    defaults.configure(settings.preset_tag, settings.copy_suffix, settings.pla_profile_prefix)
    tools.activate(settings.data_dir)
    if link is None:
        from .cc2.link import PrinterLink

        link = PrinterLink(settings)

    if camera is None:
        async def keepalive() -> None:  # as OctoEverywhere does, while anyone watches
            await link.request(1042, {"enable": True})

        camera = Camera(f"http://{settings.printer_host}:8080/?action=stream", keepalive=keepalive)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.library.recover_slices()
        prusa_link.give_back(settings.data_dir)  # a sign-in that was cut off by a restart
        if tools.stale(settings.data_dir):
            app.state.prep.start()
        await link.start()
        await camera.start()
        await app.state.slicer.start()
        watcher = asyncio.create_task(_watch_events(app), name="events")
        reread = asyncio.create_task(app.state.library.reread_models(), name="library-reread")
        marks = asyncio.create_task(app.state.library.check_support_marks(), name="support-marks")
        recorder = asyncio.create_task(app.state.telemetry.run(link), name="telemetry")
        warm = asyncio.create_task(_warm_filaments(), name="filament-cache")
        catch = asyncio.create_task(_catch_up_timelapses(app), name="timelapse-catch-up")
        sched = asyncio.create_task(app.state.scheduler.run(), name="scheduler")
        nightly = asyncio.create_task(backup.run(settings.data_dir / "printhub.db", settings.data_dir / "backups"),
                                      name="nightly-backup")
        app.state.ha = HABridge.from_settings(settings)
        ha_next = asyncio.create_task(_ha_schedule(app), name="ha-schedule")
        public = (serving(create_share_app(app.state), settings.bind, settings.share_port)
                  if serve_share and settings.share_port else contextlib.nullcontext())
        try:
            async with public:
                yield
        finally:
            for t in (nightly, ha_next, sched, catch, warm, recorder, marks, reread, watcher):
                t.cancel()
                try:
                    await t
                except asyncio.CancelledError:
                    pass
                except Exception:  # noqa: BLE001 - a task that already failed must not skip the stops below
                    log.warning("background task %s ended with an error", t.get_name(), exc_info=True)
            for stop in (app.state.slicer.stop, camera.stop, link.stop):
                try:
                    await stop()
                except Exception:  # noqa: BLE001 - every stop() must run
                    log.warning("shutdown step failed", exc_info=True)
            if hasattr(app.state.push, "stop"):
                app.state.push.stop()
            if app.state.ha:
                await asyncio.to_thread(app.state.ha.stop)
            app.state.library.shutdown()

    app = FastAPI(title="PrintEase 3D", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    @app.exception_handler(HTTPException)
    async def _http_error(request: Request, exc: HTTPException):
        return JSONResponse({"detail": exc.detail, "code": error_code(exc)}, status_code=exc.status_code,
                            headers=getattr(exc, "headers", None))

    app.state.settings = settings
    app.state.link = link
    app.state.camera = camera
    app.state.db = open_db(settings.data_dir / "printhub.db")
    app.state.prep = tools.Preparer(settings.data_dir)
    app.state.restart = lambda: None  # __main__ sets it: reload the settings and start again
    app.state.limiter = auth.RateLimiter()
    app.state.mcp_key = auth.load_or_create_mcp_key(settings.data_dir)
    app.state.gate = Gate(link, app.state.db, settings)
    app.state.library = Library(app.state.db, settings.data_dir / "library")
    app.state.gcode_store = GcodeStore(settings.data_dir / "gcode")
    app.state.history = HistoryRecorder(app.state.db, app.state.library, settings.data_dir)
    app.state.telemetry = TelemetryRecorder(app.state.db)
    app.state.shares = Shares(app.state.db, lambda: app.state.link.state)
    app.state.codelog = CodeLogger(settings.data_dir / "status_codes.jsonl")
    app.state.rebuilds = {}   # combined model id -> its last "Combine again" (busy, model_id, error)
    app.state.combining = {}  # combines running or waiting, in order: job id -> what the queue screen shows
    app.state.slicer = SliceWorker(app.state.library, lambda: list(app.state.link.state.canvas))
    app.state.http = http or PrinterHttp(settings.printer_host, settings.token)
    app.state.push = push or PushService(app.state.db, settings.data_dir)
    async def file_detail(filename: str) -> dict | None:
        reply = await link.request(*methods.build("file_detail", filename=filename))
        return reply if isinstance(reply, dict) else None

    async def spool_low(e) -> None:
        if getattr(app.state, "ha", None):
            app.state.ha.event(e)
        await app.state.push.notify(e, None)

    app.state.spools = Spools(app.state.db, spool_low,
                              slice_of=lambda row: app.state.library.get_slice(row["slice_id"]) if row.get("slice_id") else None,
                              detail=file_detail)
    app.state.history.on_finished.append(app.state.spools.on_print_finished)
    app.state.costs = Costs(app.state.db)
    app.state.estimates = Estimates(app.state.db, detail=file_detail)
    app.state.estimates.backfill()
    app.state.history.on_finished.append(app.state.estimates.on_print_finished)
    app.state.projects = Projects(app.state.db)
    app.state.queue = PrintQueue(app.state.db, app.state.library)
    app.state.calibration = CalibrationLog(app.state.db)
    app.state.scheduler = Scheduler(app.state.db, link, app.state.gate, app.state.history,
                                    lambda e: app.state.push.notify(e, None))
    app.state.scheduler.extra_s = lambda: app.state.estimates.extra()["seconds"]
    # Print later sends the slice at the start time, as the app would (the printer may be off when it is scheduled)
    from types import SimpleNamespace
    from .api.slices import upload_slice
    app.state.scheduler.upload = lambda sid: upload_slice(SimpleNamespace(app=app), sid, auth.Principal("app"))
    app.state.history.on_finished.append(app.state.costs.on_print_finished)  # after spools: uses its grams per spool
    app.state.maintenance = Maintenance(app.state.db, lambda e: app.state.push.notify(e, None))
    app.state.history.on_finished.append(app.state.maintenance.on_print_finished)
    app.state.history.on_finished.append(timelapse.schedule(app.state))
    for r in (auth_routes.router, status.router, connection_routes.router, control.router, files.router, library_routes.router, accounts_routes.router, accounts_routes.printables, accounts_routes.thingiverse, browse_routes.router, slices_routes.router, objects_routes.router, file_toolpath_routes.router, settings_routes.router, history_routes.router, spools_routes.router, camera_routes.router, share_routes.router, telemetry_routes.router, stats_routes.router, maintenance_routes.router, projects_routes.router, queue_routes.router, scheduled_routes.router,
              push_routes.router, power_routes.router, ws.router):
        app.include_router(r)
    if static_dir is not None and Path(static_dir).is_dir():
        app.mount("/", GzipStaticFiles(directory=static_dir, html=True), name="app")
    return app


async def _catch_up_timelapses(app: FastAPI) -> None:
    try:
        log.info("timelapse catch-up: %s", await timelapse.catch_up(app.state))
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - only a convenience; Make video still works
        log.warning("timelapse catch-up failed", exc_info=True)


async def _ha_schedule(app: FastAPI) -> None:
    """Tell Home Assistant about the scheduled print and whether the plug may be cut, also while the printer is off (no states arrive then)."""
    while app.state.ha:
        try:
            app.state.ha.schedule(app.state.scheduler.waiting())
        except Exception:  # noqa: BLE001 - the bridge must not stop PrintEase 3D
            log.warning("could not publish the scheduled print", exc_info=True)
        try:
            why = power_block(app.state)
        except Exception:  # noqa: BLE001 - no answer means not safe
            log.warning("could not judge whether the power may be cut", exc_info=True)
            why = "PrintEase 3D could not check the printer"
        app.state.ha.safety(why)
        await asyncio.sleep(10)


async def _send_event(s, event) -> None:
    """One event -> Home Assistant, history and the phone, with a camera frame where it helps."""
    event = queue_note(link_print(event, s.history.last_id), s.queue.next_label())
    notify = s.push.prefs().get(event.kind, True)
    keep = event.snapshot and event.kind in SNAPSHOT_KINDS
    to_ha = s.ha and event.kind in EVENT_KINDS  # independent of push mute settings
    if not notify and not keep and not to_ha:
        return  # muted: do not even wake the camera
    try:
        snap = await s.camera.snapshot(timeout=5) if event.snapshot else None  # one frame for both
    except Exception:  # noqa: BLE001 - a failed snapshot must not stop the watcher
        log.warning("could not take a snapshot for %s", event.kind, exc_info=True)
        snap = None
    if s.ha and snap:
        s.ha.preview(snap)
    if to_ha:
        s.ha.event(event)  # after its picture: HA attaches the preview as the event arrives
    try:
        await s.history.on_event(event, snap)
    except Exception:  # noqa: BLE001 - history must never block the notification
        log.warning("could not record %s in history", event.kind, exc_info=True)
    if notify:
        try:
            await s.push.notify(event, snap)
        except Exception:  # noqa: BLE001 - a failed notification must not stop the watcher
            log.warning("could not send %s notification", event.kind, exc_info=True)


async def _watch_events(app: FastAPI) -> None:
    """Every published state → events → Web Push (with a camera frame where it helps)."""
    s = app.state
    watcher = EventWatcher(s.settings.bed_cool_c)
    q = s.link.subscribe()
    try:
        while True:
            try:
                state = await asyncio.wait_for(q.get(), watcher.wait())
            except TimeoutError:  # no new state: the held "offline" is due
                for event in watcher.tick():
                    await _send_event(s, event)
                continue
            try:
                s.codelog.feed(state, datetime.now().astimezone())
            except Exception:  # noqa: BLE001 - a diagnostic log must not stop the watcher
                log.warning("could not log status codes", exc_info=True)
            try:
                await s.history.feed(state)
            except Exception:  # noqa: BLE001 - history must not stop the watcher
                log.warning("could not record history", exc_info=True)
            try:
                s.shares.feed(state)
            except Exception:  # noqa: BLE001 - sharing must not stop the watcher
                log.warning("could not check the camera share", exc_info=True)
            if s.ha and s.ha.due(state):
                try:
                    grams = {sp["tray_id"]: sp["remaining_g"] for sp in s.spools.list() if sp["tray_id"] is not None and sp["remaining_g"] is not None}
                except Exception:  # noqa: BLE001 - the bridge must not stop the watcher
                    grams = {}
                s.ha.feed(state, grams)
            for event in watcher.feed(state):
                await _send_event(s, event)
    finally:
        s.link.unsubscribe(q)
