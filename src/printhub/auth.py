"""Second layer behind Tailscale (spec §5): a PIN (scrypt-hashed) opens a session cookie; the MCP
uses a bearer key from data/mcp.key and is always source="mcp". Wrong PINs are rate limited."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import HTTPException, Request, Response, WebSocket

from .db import now_iso

COOKIE = "ph_session"
SESSION_DAYS = 30
MAX_FAILURES = 5
WINDOW_S = 300.0
LOCK_S = 300.0
LOOPBACK = {"127.0.0.1", "::1"}
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}


class AuthError(Exception):
    pass


class RateLimited(Exception):
    pass


@dataclass(frozen=True)
class Principal:
    source: str  # "app" | "mcp"


# --- PIN -------------------------------------------------------------------------------------

def _hash(pin: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(pin.encode(), salt=salt, n=n, r=r, p=p, dklen=32)


def set_pin(db: sqlite3.Connection, pin: str) -> None:
    if len(pin) < 4:
        raise ValueError("PIN must be at least 4 characters")
    salt = secrets.token_bytes(16)
    h = _hash(pin, salt, **_SCRYPT)
    v = f"scrypt${_SCRYPT['n']}${_SCRYPT['r']}${_SCRYPT['p']}${salt.hex()}${h.hex()}"
    db.execute("insert into settings (k, v) values ('pin_hash', ?) on conflict(k) do update set v=excluded.v", (v,))
    db.execute("delete from sessions")  # a new PIN logs every device out


def has_pin(db: sqlite3.Connection) -> bool:
    return db.execute("select 1 from settings where k='pin_hash'").fetchone() is not None


def verify_pin(db: sqlite3.Connection, pin: str) -> bool:
    row = db.execute("select v from settings where k='pin_hash'").fetchone()
    if not row:
        return False
    _, n, r, p, salt, h = row[0].split("$")
    return hmac.compare_digest(_hash(pin, bytes.fromhex(salt), int(n), int(r), int(p)).hex(), h)


# --- rate limiting ------------------------------------------------------------------------------

class RateLimiter:
    def __init__(self) -> None:
        self._fails: dict[str, deque] = defaultdict(deque)
        self._locked_until: dict[str, float] = {}

    def check(self, key: str) -> None:
        if self._locked_until.get(key, 0) > time.monotonic():
            raise RateLimited("too many wrong PINs; try again in a few minutes")

    def failure(self, key: str) -> None:
        now = time.monotonic()
        q = self._fails[key]
        q.append(now)
        while q and now - q[0] > WINDOW_S:
            q.popleft()
        if len(q) >= MAX_FAILURES:
            self._locked_until[key] = now + LOCK_S
            q.clear()

    def success(self, key: str) -> None:
        self._fails.pop(key, None)
        self._locked_until.pop(key, None)


def client_ip(peer: str | None, forwarded_for: str | None) -> str:
    """tailscale serve proxies from loopback and sets X-Forwarded-For; trust it only then."""
    if peer in LOOPBACK and forwarded_for:
        return forwarded_for.split(",")[0].strip()
    return peer or "unknown"


# --- sessions ---------------------------------------------------------------------------------------

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def login(db: sqlite3.Connection, limiter: RateLimiter, pin: str, ip: str) -> str:
    limiter.check(ip)
    if not verify_pin(db, pin):
        limiter.failure(ip)
        raise AuthError("wrong PIN")
    limiter.success(ip)
    return new_session(db)


def new_session(db: sqlite3.Connection) -> str:
    token = secrets.token_urlsafe(32)
    now = now_iso()
    db.execute("insert into sessions (token_hash, created, last_seen) values (?,?,?)", (_token_hash(token), now, now))
    return token


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, secure=True, samesite="strict", path="/")


def logout(db: sqlite3.Connection, token: str | None) -> None:
    if token:
        db.execute("delete from sessions where token_hash=?", (_token_hash(token),))


def session_valid(db: sqlite3.Connection, token: str | None) -> bool:
    if not token:
        return False
    row = db.execute("select last_seen from sessions where token_hash=?", (_token_hash(token),)).fetchone()
    if not row:
        return False
    last = datetime.fromisoformat(row[0])
    now = datetime.now().astimezone()
    if now - last > timedelta(days=SESSION_DAYS):
        logout(db, token)
        return False
    if now - last > timedelta(minutes=5):
        db.execute("update sessions set last_seen=? where token_hash=?", (now_iso(), _token_hash(token)))
    return True


# --- MCP key -------------------------------------------------------------------------------------------

def load_or_create_mcp_key(data_dir: Path) -> str:
    f = Path(data_dir) / "mcp.key"
    if f.is_file() and f.read_text().strip():
        return f.read_text().strip()
    f.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(32)
    f.write_text(key + "\n")
    return key


# --- FastAPI dependencies -------------------------------------------------------------------------------

def _identify(app, cookies, authorization: str | None) -> Principal | None:
    if authorization and authorization.lower().startswith("bearer "):
        given = authorization[7:].strip()
        if hmac.compare_digest(given, app.state.mcp_key):
            return Principal("mcp")
        return None
    if session_valid(app.state.db, cookies.get(COOKIE)):
        return Principal("app")
    return None


def require_session(request: Request) -> Principal:
    p = _identify(request.app, request.cookies, request.headers.get("authorization"))
    if p is None:
        raise HTTPException(401, "log in with your PIN")
    return p


def require_app(request: Request) -> Principal:
    p = require_session(request)
    if p.source != "app":
        raise HTTPException(403, "only the app may do this")
    return p


async def authenticate_ws(websocket: WebSocket) -> Principal | None:
    p = _identify(websocket.app, websocket.cookies, websocket.headers.get("authorization"))
    if p is None:
        await websocket.close(code=1008)
    return p
