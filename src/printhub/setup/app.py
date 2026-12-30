"""The setup page's server. It runs instead of the full app until a printer and a PIN are set, and answers only
a browser on this PC: before there is a PIN, nobody on the network may set one."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, Request, Response
from fastapi.responses import JSONResponse

from .. import auth
from ..config import LOOPBACK, Settings, save_printer
from ..db import open_db
from . import find
from .tools import Preparer, SetupError, activate

log = logging.getLogger(__name__)
LOCAL_ONLY = "Setup is not finished. Open PrintEase 3D on the PC it is installed on."


def needed(settings: Settings) -> bool:
    if not settings.printer_host or not settings.token:
        return True
    db = open_db(settings.data_dir / "printhub.db")
    try:
        return not auth.has_pin(db)
    finally:
        db.close()


def _host(netloc: str) -> str:
    return (urlsplit(f"//{netloc}").hostname or "").lower()


def is_local(request: Request) -> bool:
    """A browser on this PC, on our own page. Tailscale and other proxies also connect from loopback, but they add
    a forwarding header or another host name; checking Host and Origin also stops other web sites."""
    h = request.headers
    if (request.client.host if request.client else "") not in auth.LOOPBACK:
        return False
    if any(k in h for k in ("x-forwarded-for", "x-forwarded-host", "forwarded", "tailscale-user-login")):
        return False
    if _host(h.get("host", "")) not in LOOPBACK:
        return False
    origin = h.get("origin")
    return origin is None or urlsplit(origin).netloc.lower() == h.get("host", "").lower()


def create_setup_app(settings: Settings, static_dir: Path | None, preparer: Preparer | None = None,
                     restart: Callable[[], None] = lambda: None) -> FastAPI:
    activate(settings.data_dir)
    app = FastAPI(title="PrintEase 3D setup", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.prep = preparer or Preparer(settings.data_dir)
    app.state.restart = restart

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        if not is_local(request):
            return JSONResponse({"detail": LOCAL_ONLY, "code": "setup_elsewhere"}, 403)
        if request.method == "POST" and not request.headers.get("content-type", "").startswith("application/json"):
            return JSONResponse({"detail": "JSON only", "code": "unsupported_type"}, 415)
        return await call_next(request)

    @app.exception_handler(SetupError)
    async def _setup_error(request: Request, exc: SetupError):
        return JSONResponse({"detail": str(exc), "code": "setup"}, 400)

    def state() -> dict:
        s = app.state.settings
        return {"needed": True, "tools": app.state.prep.status(), "printer_host": s.printer_host,
                "printer_ok": bool(s.printer_host and s.token)}

    @app.get("/api/setup")
    def get_state() -> dict:
        return state()

    @app.post("/api/setup/tools")
    def prepare() -> dict:
        app.state.prep.start()
        return state()

    @app.post("/api/setup/find")
    async def find_printer() -> dict:
        return {"found": await find.find()}

    @app.post("/api/setup/printer")
    async def set_printer(body: dict = Body(...)) -> dict:
        host, code = str(body.get("host") or "").strip(), str(body.get("code") or "").strip()
        info = await asyncio.to_thread(find.check, host, code)
        app.state.settings = save_printer(app.state.settings, host, code)
        return info

    @app.post("/api/setup/finish")
    def finish(response: Response, body: dict = Body(...)) -> dict:
        s = app.state.settings
        if not (s.printer_host and s.token):
            raise SetupError("Connect the printer first.")
        db = open_db(s.data_dir / "printhub.db")
        try:
            try:
                auth.set_pin(db, str(body.get("pin") or ""))
            except ValueError as e:
                raise SetupError(str(e)) from e
            auth.set_session_cookie(response, auth.new_session(db))
        finally:
            db.close()
        app.state.restart()
        return {"ok": True}

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def not_yet(rest: str):
        return JSONResponse({"detail": "Setup is not finished", "code": "setup_needed"}, 503)

    if static_dir is not None and Path(static_dir).is_dir():
        from ..app import GzipStaticFiles
        app.mount("/", GzipStaticFiles(directory=static_dir, html=True), name="app")
    return app
