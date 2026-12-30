"""The public, view-only server for camera share links.

It is its own app on its own port so that Tailscale Funnel can make it public while PrintEase 3D
itself stays tailnet-only. It holds three read routes under /s/<token> and nothing else: no
login, no controls, no files. Never add a route here that changes anything.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from . import auth
from .api.camera import mjpeg
from .share import MAX_VIEWERS, PRINT_STATES, frames

log = logging.getLogger(__name__)

HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",  # the address is the key
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; img-src 'self'; connect-src 'self'; "
                               "style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'",
}

_HEAD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>3D printer camera</title>
<style>
body{margin:0;background:#0b0b0d;color:#f4f4f5;font:16px/1.45 system-ui,sans-serif}
main{max-width:720px;margin:0 auto;padding:16px}
img{display:block;width:100%;aspect-ratio:16/9;object-fit:cover;background:#000;border-radius:16px}
h1{font-size:18px;margin:16px 0 8px;overflow-wrap:anywhere}
.bar{height:8px;background:#27272a;border-radius:4px;overflow:hidden}
.bar i{display:block;height:100%;width:0;background:#34d399}
p{color:#a1a1aa;font-size:14px;margin:8px 0}
.end{text-align:center;padding-top:30vh;color:#f4f4f5;font-size:18px}
[hidden]{display:none}
</style></head><body><main>"""

ENDED_PAGE = _HEAD + '<p class="end">This stream has ended</p></main></body></html>'

VIEWER_PAGE = _HEAD + """<img id="video" alt="Live camera">
<p id="note" hidden>No video right now (at most 5 people can watch). Trying again…</p>
<h1 id="name"></h1>
<div id="job" hidden><div class="bar"><i id="fill"></i></div><p id="detail"></p></div>
</main><script>
const base = location.pathname.replace(/\\/+$/, "");
const el = (id) => document.getElementById(id);
const video = el("video");
let over = false;
const play = () => { if (!over) video.src = base + "/stream?" + Date.now(); };
video.onload = () => { el("note").hidden = true; };
video.onerror = () => { if (!over) { el("note").hidden = false; setTimeout(play, 5000); } };
function end() {
  over = true;
  video.removeAttribute("src");
  document.querySelector("main").innerHTML = '<p class="end">This stream has ended</p>';
}
function left(s) {
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  return (h ? h + " h " : "") + m + " min left";
}
async function poll() {
  try {
    const r = await fetch(base + "/status", { cache: "no-store" });
    if (r.status === 410 || r.status === 404) return end();
    if (r.ok) {
      const s = await r.json();
      el("name").textContent = s.printing ? s.filename || "Printing" : "Not printing right now";
      el("job").hidden = !s.printing;
      el("fill").style.width = (s.progress || 0) + "%";
      el("detail").textContent = [
        s.paused ? "Paused" : null,
        s.progress != null ? s.progress + "%" : null,
        s.remaining_s ? left(s.remaining_s) : null,
        s.total_layers ? "layer " + s.layer + " of " + s.total_layers : null,
      ].filter(Boolean).join(" · ");
    }
  } catch (e) { /* a dropped connection: try again */ }
  setTimeout(poll, 3000);
}
play();
poll();
</script></body></html>"""


class _Viewer(StreamingResponse):
    """A video response that holds one of the viewer places until it is over, however it ends."""

    def __init__(self, shares, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self.shares = shares
        shares.viewers += 1

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.shares.viewers -= 1


def create_share_app(state) -> Starlette:
    """`state` is the main app's state: the same share store, printer link and camera relay."""
    limiter = auth.RateLimiter()

    def refuse(request: Request) -> Response | None:
        ip = auth.client_ip(request.client.host if request.client else None,
                            request.headers.get("x-forwarded-for"))
        try:
            limiter.check(ip)
        except auth.RateLimited:
            return Response(status_code=429)
        token = request.path_params["token"]
        if state.shares.alive(token):
            return None
        if state.shares.known(token):
            return Response(status_code=410, headers=HEADERS)
        limiter.failure(ip)
        return Response(status_code=404)

    async def page(request: Request) -> Response:
        no = refuse(request)
        if no is None:
            return HTMLResponse(VIEWER_PAGE, headers=HEADERS)
        return HTMLResponse(ENDED_PAGE, 410, headers=HEADERS) if no.status_code == 410 else no

    async def status(request: Request) -> Response:
        if no := refuse(request):
            return no
        s = state.link.state
        printing = s.online and s.state in PRINT_STATES
        # named one by one: nothing else about the printer is public
        keys = ("filename", "progress", "remaining_s", "layer", "total_layers")
        return JSONResponse({"printing": printing, "paused": printing and s.state == "paused",
                             **{k: getattr(s, k) if printing else None for k in keys}}, headers=HEADERS)

    async def stream(request: Request) -> Response:
        if no := refuse(request):
            return no
        if request.method == "HEAD":
            return Response(headers=HEADERS)
        if state.shares.viewers >= MAX_VIEWERS:
            return Response(status_code=503, headers=HEADERS)
        video = mjpeg(frames(state.shares, state.camera, request.path_params["token"]))
        return _Viewer(state.shares, video, headers=HEADERS,
                       media_type="multipart/x-mixed-replace; boundary=frame")

    app = Starlette(routes=[Route("/s/{token}", page), Route("/s/{token}/status", status),
                            Route("/s/{token}/stream", stream)])
    app.router.redirect_slashes = False
    return app


class _Server(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self):  # the main server owns Ctrl+C
        yield


@contextlib.asynccontextmanager
async def serving(app: Starlette, host: str, port: int):
    """Run the share server beside PrintEase 3D, on the same event loop. If the port is taken,
    PrintEase 3D runs without it."""
    try:
        sock = socket.create_server((host, port), family=socket.AF_INET6 if ":" in host else socket.AF_INET)
    except OSError as e:
        log.warning("camera sharing is off: cannot listen on %s:%s (%s)", host, port, e)
        yield
        return
    # access_log off: every address holds a share token
    server = _Server(uvicorn.Config(app, lifespan="off", access_log=False, log_config=None,
                                    timeout_graceful_shutdown=2))
    task = asyncio.create_task(server.serve(sockets=[sock]), name="share-server")
    try:
        yield
    finally:
        server.should_exit = True
        try:
            await task
        except Exception:  # noqa: BLE001 - shutdown must go on
            log.warning("share server ended with an error", exc_info=True)
        sock.close()
