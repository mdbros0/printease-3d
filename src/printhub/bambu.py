"""Bambu Cloud account for MakerWorld downloads (searching and reading models needs no login).

Unofficial: the same endpoints Bambu Studio and the MakerWorld site use, so they can change without
notice. Only the access token is stored (data/bambu.json); the password is passed on to Bambu and never kept.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx

BASE = "https://api.bambulab.com"
HEADERS = {"User-Agent": "PrintEase 3D", "Accept": "application/json"}


class BambuError(Exception):
    """A message fit to show the user."""


def _file(data_dir: Path) -> Path:
    return data_dir / "bambu.json"


def token(data_dir: Path | None) -> str | None:
    if data_dir is None:
        return None
    try:
        d = json.loads(_file(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    t = str(d.get("token") or "").strip() if isinstance(d, dict) else ""
    if not t or (d.get("expires_at") or 0) < time.time():
        return None
    return t


def logout(data_dir: Path) -> None:
    _file(data_dir).unlink(missing_ok=True)


async def _post(client: httpx.AsyncClient, path: str, body: dict) -> dict[str, Any]:
    try:
        r = await client.post(BASE + path, json=body, headers=HEADERS, timeout=20)
    except httpx.HTTPError as e:
        raise BambuError(f"Bambu is not reachable ({type(e).__name__})") from e
    if r.status_code == 200 and not r.text.strip():       # the "send me a code" call answers 200 with an empty body
        return {}
    try:
        data = r.json()
    except ValueError:
        raise BambuError(f"Bambu answered HTTP {r.status_code} with something unreadable")
    if r.status_code != 200:
        raise BambuError(str(data.get("error") or data.get("message") or f"Bambu answered HTTP {r.status_code}") if isinstance(data, dict) else "Bambu refused the request")
    return data if isinstance(data, dict) else {}


async def _send_code(client: httpx.AsyncClient, email: str) -> None:
    await _post(client, "/v1/user-service/user/sendemail/code", {"email": email, "type": "codeLogin"})


async def login(client: httpx.AsyncClient, data_dir: Path, email: str, password: str = "", code: str = "") -> str:
    """Returns "ok" when logged in, or "code_needed" after Bambu has e-mailed a verification code."""
    email = email.strip()
    if not email:
        raise BambuError("Enter your Bambu e-mail")
    if not password and not code:  # no password needed at all: Bambu mails a code
        await _send_code(client, email)
        return "code_needed"
    data = await _post(client, "/v1/user-service/user/login", {"account": email, "code": code} if code else {"account": email, "password": password})
    if not data.get("accessToken"):
        kind = data.get("loginType")
        if kind == "verifyCode":
            await _send_code(client, email)
            return "code_needed"
        if kind == "tfa":
            raise BambuError("This account uses an authenticator app (two-step login), which PrintEase 3D does not support yet")
        raise BambuError("Bambu did not log you in (check the e-mail and password)")
    expires = int(data.get("expiresIn") or 0) or 90 * 86400
    data_dir.mkdir(parents=True, exist_ok=True)
    _file(data_dir).write_text(json.dumps({"token": data["accessToken"], "expires_at": time.time() + expires - 3600}), encoding="utf-8")
    return "ok"
