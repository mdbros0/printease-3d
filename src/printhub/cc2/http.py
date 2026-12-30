"""The CC2's HTTP server (port 80): system info, chunked upload, download.

Phase 0: the server is effectively single-connection. An aborted download stalled the next
request while the printer kept sending. So: one request at a time (a lock shared by every
call), and every response is read to the end. The MCP package keeps its own copy
(orcaslicer_mcp.elegoo) until Task 14 moves the MCP onto this backend.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import re
import threading
import time
import urllib.parse
from pathlib import Path

from .link import PrinterError
from .state import api_error_name

CHUNK = 1024 * 1024
CONNECT_TIMEOUT = 15.0
ANSWER_TIMEOUT = 10.0  # a download that exists starts within a second; a deleted file is never answered


HEAD_MAX = 4 * 1024 * 1024
# the first G-code command (or Orca's executable-block marker) ends the header
_HEAD_END = re.compile(rb"\n(?:; EXECUTABLE_BLOCK_START|[GMT]\d)")


class PrinterHttpError(PrinterError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def _json(status: int, body: bytes) -> dict:
    text = body.decode("utf-8", "replace")
    if status in (401, 403):
        raise PrinterHttpError(f"HTTP {status}: invalid access code or printer not in LAN-only mode", status)
    if status >= 400:
        raise PrinterHttpError(f"HTTP {status}: {text[:300]}", status)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise PrinterHttpError(f"unexpected response: {text[:300]}", status) from None
    if not isinstance(data, dict) or data.get("error_code", -1) != 0:
        code = data.get("error_code") if isinstance(data, dict) else None
        raise PrinterHttpError(f"printer error {api_error_name(code)}: {text[:300]}", status)
    return data


class PrinterHttp:
    def __init__(self, host: str, token: str, timeout: float = 180.0) -> None:
        self.host, self.token, self.timeout = host, token, timeout
        self._lock = threading.Lock()

    def _conn(self, timeout: float | None = None) -> http.client.HTTPConnection:
        hostname, _, port = self.host.partition(":")
        return http.client.HTTPConnection(hostname, int(port or 80), timeout=timeout or self.timeout)

    def _q(self) -> str:
        return urllib.parse.quote(self.token, safe="")

    def system_info(self) -> dict:
        with self._lock:
            conn = self._conn()
            try:
                conn.request("GET", f"/system/info?X-Token={self._q()}",
                             headers={"X-Token": self.token, "Accept": "application/json"})
                resp = conn.getresponse()
                return _json(resp.status, resp.read())
            except OSError as e:
                raise PrinterHttpError(f"printer unreachable: {e}") from None
            finally:
                conn.close()

    def upload(self, data: bytes, name: str) -> dict:
        """Chunked PUT over ONE keep-alive connection (a new connection per chunk made the
        printer keep only the last chunk, error 9004). 429 = busy, retried; 400 = printing."""
        if not data:
            raise PrinterHttpError("file is empty")
        md5 = hashlib.md5(data).hexdigest()
        with self._lock:
            conn = self._conn()
            try:
                for offset in range(0, len(data), CHUNK):
                    chunk = data[offset:offset + CHUNK]
                    headers = {"Accept": "application/json", "Content-Type": "application/octet-stream",
                               "Content-Range": f"bytes {offset}-{offset + len(chunk) - 1}/{len(data)}",
                               "X-File-Name": name, "X-File-MD5": md5, "X-Token": self.token}
                    for attempt in range(8):
                        try:
                            conn.request("PUT", "/upload", body=chunk, headers=headers)
                            resp = conn.getresponse()
                            body = resp.read()
                        except OSError as e:
                            raise PrinterHttpError(f"printer unreachable during upload: {e}") from None
                        if resp.status == 429 and attempt < 7:
                            time.sleep(1.0 * (attempt + 1))
                            continue
                        _json(resp.status, body)
                        break
            finally:
                conn.close()
        return {"uploaded": name, "bytes": len(data), "md5": md5}

    def _get_file(self, conn: http.client.HTTPConnection, file_name: str) -> http.client.HTTPResponse:
        """Ask for a file and wait only ANSWER_TIMEOUT for the reply to start (then the normal timeout
        for the body), so a file deleted at the printer can't hold the single connection for minutes."""
        conn.request("GET", f"/download?file_name={urllib.parse.quote(file_name, safe='/')}"
                            f"&X-Token={self._q()}", headers={"X-Token": self.token})
        sock = conn.sock
        sock.settimeout(ANSWER_TIMEOUT)
        try:
            resp = conn.getresponse()
        except TimeoutError:
            raise PrinterHttpError(f"the printer did not answer for {file_name}", 404) from None
        sock.settimeout(self.timeout)
        return resp

    def download(self, file_name: str, dest: Path) -> Path:
        """GET /download?file_name=…, streamed to dest (via a temp file), always read to the end."""
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        with self._lock:
            conn = self._conn()
            try:
                resp = self._get_file(conn, file_name)
                if resp.status != 200:
                    _json(resp.status, resp.read())  # raises for >= 400
                    raise PrinterHttpError(f"HTTP {resp.status} downloading {file_name}", resp.status)
                with open(tmp, "wb") as f:
                    while block := resp.read(256 * 1024):
                        f.write(block)
            except OSError as e:
                raise PrinterHttpError(f"printer unreachable during download: {e}") from None
            finally:
                conn.close()
        os.replace(tmp, dest)
        return dest

    def exists(self, file_name: str, timeout: float = 8.0) -> bool:
        """Is this file really on the printer? A missing file is not a 404: the printer just never answers, so
        only a short read timeout tells. (The history list keeps entries for files deleted at the printer.)"""
        with self._lock:
            conn = self._conn(timeout)
            try:
                conn.request("GET", f"/download?file_name={urllib.parse.quote(file_name, safe='/')}"
                                    f"&X-Token={self._q()}", headers={"X-Token": self.token})
                resp = conn.getresponse()
                resp.read1(1)
                return resp.status == 200
            except (OSError, http.client.HTTPException):
                return False
            finally:
                conn.close()

    def download_head(self, file_name: str, max_bytes: int = HEAD_MAX) -> bytes:
        """The leading comment block of a G-code file (where slicers put thumbnails), then hang up.
        A whole-file download makes the printer show "file transferring" for as long as it takes."""
        with self._lock:
            conn = self._conn()
            try:
                resp = self._get_file(conn, file_name)
                if resp.status != 200:
                    _json(resp.status, resp.read())
                    raise PrinterHttpError(f"HTTP {resp.status} downloading {file_name}", resp.status)
                buf = b""
                while len(buf) < max_bytes and (block := resp.read1(64 * 1024)):
                    start = max(0, len(buf) - 64)
                    buf += block
                    m = _HEAD_END.search(buf, start)
                    if m:
                        return buf[:m.start() + 1]
                return buf
            except OSError as e:
                raise PrinterHttpError(f"printer unreachable during download: {e}") from None
            finally:
                conn.close()


_THUMB = re.compile(r"^; thumbnail(?:_PNG)? begin (\d+)x(\d+) \d+\s*$")


def extract_thumbnail(gcode: bytes | str) -> bytes | None:
    """The largest PNG thumbnail embedded by the slicer (`; thumbnail begin WxH len`), or None.
    CLI slices (the MCP) have none; GUI slices do."""
    text = gcode.decode("utf-8", "replace") if isinstance(gcode, bytes) else gcode
    best: tuple[int, bytes] | None = None
    lines = iter(text.splitlines())
    for line in lines:
        m = _THUMB.match(line)
        if not m:
            continue
        parts = []
        for body in lines:
            if body.startswith("; thumbnail") and "end" in body:
                break
            parts.append(body[1:].strip())
        try:
            png = base64.b64decode("".join(parts), validate=True)
        except ValueError:
            continue
        area = int(m.group(1)) * int(m.group(2))
        if png.startswith(b"\x89PNG") and (best is None or area > best[0]):
            best = (area, png)
    return best[1] if best else None
