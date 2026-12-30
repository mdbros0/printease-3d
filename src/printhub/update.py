"""New versions of the installed Windows app, from the project's GitHub releases.

The tray app looks once a day, and the app when it is opened or asked to. What was found is in data/update.json; the app shows it, and nothing is installed
until the person presses Update. The download must match the checksum GitHub lists for it.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

REPO = "mdbros0/printease-3d"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
OPEN_EVERY_S = 4 * 3600  # opening the app looks again when the last look is older than this
MAX_BYTES = 400_000_000
HEADERS = {"User-Agent": "PrintEase 3D"}


class UpdateError(Exception):
    """A message fit to show the user."""


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    sha256: str


def parts(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in version.split(".")) if re.fullmatch(r"\d+(\.\d+){1,3}", version or "") else ()


def newer(version: str, than: str) -> bool:
    return bool(parts(version) and parts(than)) and parts(version) > parts(than)


def parse(data: dict) -> Release | None:
    """The installer of a published release; None when it has none we can check."""
    version = str(data.get("tag_name") or "").removeprefix("v")
    if not parts(version) or data.get("draft") or data.get("prerelease"):
        return None
    for a in data.get("assets") or []:
        url, digest = str(a.get("browser_download_url") or ""), str(a.get("digest") or "")
        if (a.get("name") == f"PrintEase-3D-Setup-{version}.exe" and url.startswith(f"https://github.com/{REPO}/releases/download/")
                and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
            return Release(version, url, digest[7:])
    return None


def look(client: httpx.Client) -> Release:
    """The newest release; UpdateError says why there is no answer."""
    try:
        r = client.get(API, headers={**HEADERS, "Accept": "application/vnd.github+json"}, timeout=20)
    except httpx.HTTPError as e:
        raise UpdateError("Could not reach GitHub. Check the PC's internet connection") from e
    if r.status_code in (403, 429):
        raise UpdateError("GitHub is limiting requests right now. Try again in an hour")
    if r.status_code != 200:
        raise UpdateError(f"GitHub answered HTTP {r.status_code}. Try again later")
    try:
        found = parse(r.json())
    except (ValueError, AttributeError, TypeError):
        found = None
    if found is None:
        raise UpdateError("The newest version has no installer yet. Try again later")
    return found


def latest(client: httpx.Client) -> Release | None:
    try:
        return look(client)
    except UpdateError:
        return None


def check(data_dir: Path, current: str, client: httpx.Client) -> dict | None:
    """Look now and remember the answer; returns what `found` does. UpdateError when GitHub gave none."""
    _write(data_dir, tried=time.time())
    r = look(client)
    _write(data_dir, checked=time.time())
    known = found(data_dir, current)
    if newer(r.version, current) and (known is None or known["version"] != r.version):
        save(data_dir, r.version)
    return found(data_dir, current)


def checked(data_dir: Path) -> float | None:
    """When GitHub last answered."""
    return _time(data_dir, "checked")


def due(data_dir: Path, every_s: float) -> bool:
    """No look in the last `every_s` seconds, also counting the time the PC slept (and a clock set back)."""
    t = _time(data_dir, "tried")
    return t is None or not 0 <= time.time() - t < every_s


def download(client: httpx.Client, release: Release, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("PrintEase-3D-Setup-*"):
        old.unlink(missing_ok=True)
    final = folder / f"PrintEase-3D-Setup-{release.version}.exe"
    part, h, got = final.with_suffix(".part"), hashlib.sha256(), 0
    try:
        with client.stream("GET", release.url, headers=HEADERS, timeout=60, follow_redirects=True) as r, part.open("wb") as f:
            if r.status_code != 200:
                raise UpdateError(f"GitHub answered HTTP {r.status_code}")
            for chunk in r.iter_bytes(1 << 20):
                got += len(chunk)
                if got > MAX_BYTES:
                    raise UpdateError("The download is larger than it should be")
                h.update(chunk)
                f.write(chunk)
        if h.hexdigest() != release.sha256:
            raise UpdateError("The download is damaged")
        part.replace(final)
    except httpx.HTTPError as e:
        raise UpdateError("The download failed. Check the internet connection") from e
    except OSError as e:
        raise UpdateError("The download could not be saved. Is the disk full?") from e
    finally:
        part.unlink(missing_ok=True)
    return final


def _note(data_dir: Path) -> Path:
    return data_dir / "update.json"


def _read(data_dir: Path) -> dict:
    try:
        d = json.loads(_note(data_dir).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data_dir: Path, **new) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    _note(data_dir).write_text(json.dumps({**_read(data_dir), **new}), encoding="utf-8")


def _time(data_dir: Path, key: str) -> float | None:
    t = _read(data_dir).get(key)
    return float(t) if isinstance(t, (int, float)) and not isinstance(t, bool) else None


def save(data_dir: Path, version: str, error: str = "") -> None:
    _write(data_dir, version=version, error=error)


def tell(data_dir: Path, version: str) -> bool:
    """True the first time for a version: the tray says it once."""
    if _read(data_dir).get("told") == version:
        return False
    _write(data_dir, told=version)
    return True


def found(data_dir: Path, current: str) -> dict | None:
    """What the app shows: {"version", "error"} of a newer version, else None."""
    d = _read(data_dir)
    v = str(d.get("version") or "")
    return {"version": v, "error": str(d.get("error") or "")} if newer(v, current) else None
