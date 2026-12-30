"""Prusa account sign-in, so Printables lets PrintEase 3D download (it asks anonymous callers for a human check).

Unofficial: the OAuth client id is the one PrusaSlicer publishes in its source, so Prusa can stop this at any
time. The password is typed on Prusa's own page; only the tokens are stored (data/printables.json).
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

TOKEN_URL = "https://account.prusa3d.com/o/token/"
AUTHORIZE_URL = "https://account.prusa3d.com/o/authorize/"
REDIRECT_URI = "prusaslicer://login"   # the one registered for the client id
CLIENT_ID = "oamhmhZez7opFosnwzElIgE2oGgI2iJORSkw587O"   # PrusaSlicer, src/slic3r/Utils/ServiceConfig.cpp

PENDING_S = 900   # how long a started sign-in may take


class PrusaError(Exception):
    """A message fit to show the user."""


class _Refused(PrusaError):
    """Prusa said no (as opposed to not being reachable)."""


def _file(data_dir: Path) -> Path:
    return data_dir / "printables.json"


def _load(data_dir: Path | None) -> dict:
    if data_dir is None:
        return {}
    try:
        d = json.loads(_file(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def connected(data_dir: Path | None) -> bool:
    return bool(_load(data_dir).get("refresh"))


def logout(data_dir: Path) -> None:
    _file(data_dir).unlink(missing_ok=True)


async def _grant(client: httpx.AsyncClient, data_dir: Path, form: dict) -> str:
    try:
        r = await client.post(TOKEN_URL, data={**form, "client_id": CLIENT_ID}, headers={"User-Agent": "PrintEase 3D"}, timeout=20)
        data = r.json()
    except httpx.HTTPError as e:
        raise PrusaError(f"Prusa is not reachable ({type(e).__name__})") from e
    except ValueError as e:
        raise PrusaError(f"Prusa answered HTTP {r.status_code} with something unreadable") from e
    if r.status_code != 200 or not data.get("access_token"):
        why = str(data.get("error_description") or data.get("error") or f"HTTP {r.status_code}")
        if "mfa" in why.lower():
            why = "this account uses two-step login, which PrintEase 3D does not support"
        raise (_Refused if r.status_code < 500 else PrusaError)(f"Prusa did not sign you in: {why}")
    data_dir.mkdir(parents=True, exist_ok=True)
    _file(data_dir).write_text(json.dumps({
        "access": data["access_token"], "refresh": data.get("refresh_token") or form.get("refresh_token", ""),
        "expires_at": time.time() + int(data.get("expires_in") or 3600) - 60}), encoding="utf-8")
    return data["access_token"]


def _pending(data_dir: Path) -> Path:
    return data_dir / "printables_pending.json"


def pending(data_dir: Path) -> str | None:
    """The secret of a sign-in started in the last quarter of an hour, else None."""
    try:
        if time.time() - _pending(data_dir).stat().st_mtime > PENDING_S:
            return None
        return json.loads(_pending(data_dir).read_text(encoding="utf-8"))["verifier"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def clear_pending(data_dir: Path) -> None:
    _pending(data_dir).unlink(missing_ok=True)


def start_sign_in(data_dir: Path) -> str:
    """The link to open in a browser (the same flow PrusaSlicer uses). Its secret waits on disk for the
    link handler (printhub.prusa_link), which runs as its own process."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = urlencode({"client_id": CLIENT_ID, "response_type": "code", "code_challenge": challenge,
                       "code_challenge_method": "S256", "scope": "basic_info", "redirect_uri": REDIRECT_URI,
                       "choose_account": "1"})
    data_dir.mkdir(parents=True, exist_ok=True)
    _pending(data_dir).write_text(json.dumps({"verifier": verifier}), encoding="utf-8")
    return f"{AUTHORIZE_URL}?{query}"


async def finish_sign_in(client: httpx.AsyncClient, data_dir: Path, pasted: str, verifier: str) -> None:
    """`pasted`: the prusaslicer://login?code=... link the browser ended on."""
    found = re.search(r"prusaslicer://login/?\?(?:[^'\"\s]*&)?code=([A-Za-z0-9._~-]+)", pasted or "")
    if not found:
        raise PrusaError("That was not a Prusa sign-in link")
    try:
        await _grant(client, data_dir, {"grant_type": "authorization_code", "code": found.group(1),
                                        "redirect_uri": REDIRECT_URI, "code_verifier": verifier})
    except _Refused as e:
        raise PrusaError(f"{e}. Press Start sign-in and try again") from e


async def token(client: httpx.AsyncClient, data_dir: Path | None) -> str | None:
    """A current access token, renewing it when it has run out; None when not signed in."""
    d = _load(data_dir)
    if not d.get("refresh"):
        return None
    if d.get("access") and (d.get("expires_at") or 0) > time.time():
        return d["access"]
    try:
        return await _grant(client, data_dir, {"grant_type": "refresh_token", "refresh_token": d["refresh"]})
    except _Refused:
        logout(data_dir)
    except PrusaError:
        pass
    return None
