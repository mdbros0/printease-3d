"""Open PrintEase 3D on the phone: the state of Tailscale on this PC, and switching on its private https address."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

INSTALL = "https://tailscale.com/download"
_LINK = re.compile(r"https://login\.tailscale\.com/\S+")


class PhoneError(Exception):
    """A message fit to show the user."""


def exe() -> str | None:
    found = shutil.which("tailscale")
    if found:
        return found
    p = Path("C:/Program Files/Tailscale/tailscale.exe")
    return str(p) if p.is_file() else None


def _run(*args: str, timeout: float = 10.0) -> str:
    cmd = exe()
    if cmd is None:
        raise PhoneError("Tailscale is not installed")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run([cmd, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, creationflags=flags)
    if r.returncode != 0:
        raise PhoneError((r.stderr or r.stdout).strip()[:300] or "Tailscale did not answer")
    return r.stdout


def _json(*args: str) -> dict:
    try:
        d = json.loads(_run(*args) or "{}")
    except (ValueError, OSError, subprocess.TimeoutExpired) as e:
        raise PhoneError("Tailscale did not answer") from e
    return d if isinstance(d, dict) else {}


def _proxied(serve: dict, host: str) -> str | None:
    """Where https://<host>/ goes now, or None."""
    web = ((serve.get("Web") or {}).get(f"{host}:443") or {}).get("Handlers") or {}
    h = web.get("/")
    return None if h is None else str(h.get("Proxy") or "something else")


def qr(text: str) -> list[str]:
    import segno

    return ["".join("1" if c else "0" for c in row) for row in segno.make(text, error="m", micro=False).matrix]


def status(port: int) -> dict:
    """step: install | login | enable | busy | ready. `ready` also carries the address and its QR code."""
    if exe() is None:
        return {"step": "install", "url": INSTALL}
    try:
        st = _json("status", "--json")
        if st.get("BackendState") != "Running":
            return {"step": "login", "url": st.get("AuthURL") or ""}
        host = str((st.get("Self") or {}).get("DNSName") or "").rstrip(".")
        target = _proxied(_json("serve", "status", "--json"), host)
    except PhoneError as e:
        return {"step": "login", "url": "", "error": str(e)}
    if target is None:
        return {"step": "enable", "url": ""}
    if not re.fullmatch(rf"http://(127\.0\.0\.1|localhost):{port}/?", target):
        return {"step": "busy", "url": ""}  # another program uses the address: never take it over
    url = f"https://{host}/"
    return {"step": "ready", "url": url, "qr": qr(url)}


def disable(port: int) -> bool:
    """When the app is removed: switch its address off, if that address leads to this app and to nothing else."""
    if status(port)["step"] != "ready":
        return False
    host = str((_json("status", "--json").get("Self") or {}).get("DNSName") or "").rstrip(".")
    web = _json("serve", "status", "--json").get("Web") or {}
    if set((web.get(f"{host}:443") or {}).get("Handlers") or {}) != {"/"}:
        return False
    _run("serve", "--https=443", "off")
    return True


def enable(port: int) -> dict:
    """Private to the user's own Tailscale devices (serve, never funnel)."""
    now = status(port)
    if now["step"] != "enable":
        return now
    cmd = exe()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    p = subprocess.Popen([cmd, "serve", "--bg", str(port)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace", creationflags=flags)
    try:
        out, _ = p.communicate(timeout=15)
    except subprocess.TimeoutExpired:  # it waits while https is not allowed yet, after printing where to allow it
        p.kill()
        out, _ = p.communicate()
    link = _LINK.search(out or "")
    if link:
        return {"step": "allow", "url": link.group(0)}
    if p.returncode != 0:
        raise PhoneError((out or "").strip()[:300] or "Tailscale could not switch on the address")
    return status(port)
