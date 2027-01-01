"""Shared test doubles: a fake PrinterLink and a fake CC2 HTTP server."""

import asyncio
import json
import time
import threading
import urllib.parse
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from printhub.cc2.state import PrinterState, Slot

TOKEN = "abc123"
SLOTS = [Slot(0, i, "PLA", "PLA", c, 1) for i, c in enumerate(["#FFFFFF", "#000000", "#F72221", "#898989"])]
IDLE = PrinterState(online=True, state="idle", sub_state=0, canvas=SLOTS, homed_axes="xyz",
                    nozzle_c=24.5, nozzle_target=0, bed_target=0, active_tray=(0, 3))
PRINTING = replace(IDLE, state="printing", filename="a.gcode", progress=12)


class FakeLink:
    """Stands in for PrinterLink. The app runs on TestClient's own event loop, so pushes hop
    threads with call_soon_threadsafe. `replies` maps a method number to its result."""

    def __init__(self, state=IDLE, replies=None):
        self.state = state
        self.raw: dict = {}
        self.replies = dict(replies or {})
        self.sent: list[tuple[int, dict]] = []
        self.fail: Exception | None = None
        self.started = self.stopped = False
        self.subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []

    async def start(self):
        self.started = True

    async def stop(self):
        self.stopped = True

    def heard_age(self) -> float:
        return 0.0

    def subscribe(self):
        q: asyncio.Queue = asyncio.Queue()
        q.put_nowait(self.state)
        self.subs.append((asyncio.get_running_loop(), q))
        return q

    def unsubscribe(self, q):
        self.subs = [(lp, x) for lp, x in self.subs if x is not q]

    def push(self, s):
        self.state = s
        for lp, q in self.subs:
            lp.call_soon_threadsafe(q.put_nowait, s)

    async def request(self, method, params, timeout=None):
        if self.fail:
            raise self.fail
        self.sent.append((method, params))
        r = self.replies.get(method, {})
        return {"error_code": 0, **(r(params) if callable(r) else r)}


class FakePrinterHttp(BaseHTTPRequestHandler):
    """The CC2's port-80 server: /system/info, chunked PUT /upload, GET /download."""

    files: dict[str, bytes] = {}
    received: dict[str, bytes] = {}
    downloads: list[str] = []
    upload_status = 200
    silent: set[str] = set()  # like a file deleted from a real CC2: the request is never answered

    def _reply(self, status, body):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.headers.get("X-Token") != TOKEN:
            return self._reply(401, {})
        url = urllib.parse.urlparse(self.path)
        if url.path == "/system/info":
            return self._reply(200, {"error_code": 0, "system_info": {"sn": "SN1"}})
        name = urllib.parse.parse_qs(url.query).get("file_name", [""])[0]
        FakePrinterHttp.downloads.append(name)
        if name in self.silent:
            time.sleep(1.0)
            self.close_connection = True
            return
        if name not in self.files:
            return self._reply(404, {"error_code": 1004})
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.files[name])))
        self.end_headers()
        body = self.files[name]
        try:  # in blocks, so a client that hangs up early just ends the reply
            for i in range(0, len(body), 64 * 1024):
                self.wfile.write(body[i:i + 64 * 1024])
        except OSError:
            pass

    def do_PUT(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("X-Token") != TOKEN:
            return self._reply(401, {})
        if self.upload_status != 200:
            return self._reply(self.upload_status, {"error_code": 1})
        name = self.headers["X-File-Name"]
        FakePrinterHttp.received[name] = FakePrinterHttp.received.get(name, b"") + body
        self._reply(200, {"error_code": 0})

    def log_message(self, *a):
        pass


def start_fake_printer_http():
    FakePrinterHttp.files, FakePrinterHttp.received, FakePrinterHttp.downloads = {}, {}, []
    FakePrinterHttp.silent = set()
    FakePrinterHttp.upload_status = 200
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakePrinterHttp)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"127.0.0.1:{srv.server_port}"
