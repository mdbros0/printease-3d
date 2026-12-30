"""What slicing needs besides PrintEase 3D: OrcaSlicer itself and the CC2's profile files.

Both are used from where they already are when possible. Otherwise they are downloaded from OrcaSlicer's own
GitHub into the data folder, pinned to one tested release and checked by hash. OrcaSlicer stays a separate,
unmodified program."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import shutil
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable
from urllib.parse import quote

import httpx

from orcaslicer_mcp import orca

from .. import defaults

log = logging.getLogger(__name__)
HERE = Path(__file__).parent
MANIFEST = json.loads((HERE / "profiles.json").read_text(encoding="utf-8"))
TAG = MANIFEST["tag"]
RAW = f"https://raw.githubusercontent.com/OrcaSlicer/OrcaSlicer/{TAG}/resources/profiles/"
RELEASE = f"https://github.com/OrcaSlicer/OrcaSlicer/releases/download/{TAG}/"
ORCA_ZIPS = {  # machine -> (file, sha256, bytes)
    "AMD64": (f"OrcaSlicer_Windows_{TAG.upper()}_x64_portable.zip",
              "730892ef174b0197e896234b8ade9df184966d2bec80cc83c8522715a25df54f", 201919243),
    "ARM64": (f"OrcaSlicer_Windows_{TAG.upper()}_arm64_portable.zip",
              "af17953d1735f8081abf8f65feb14a0439f97f4b6a63bc9f68b40b1ac3efd6cd", 184418618),
}
VENDOR = "Elegoo"
OFFLINE = "Could not download it. Check this PC's internet connection and try again."


class SetupError(Exception):
    """A message fit to show the user."""


def _profiles(data_dir: Path) -> Path:
    return data_dir / "orca-profiles"  # only ever ours, so it may be replaced


def _own_orca(data_dir: Path) -> Path | None:
    return next((data_dir / "orcaslicer").rglob("orca-slicer.exe"), None)


def activate(data_dir: Path) -> None:
    """Point the slicing code at the downloaded copies. A path the user set, or profiles next to the code, win."""
    os.environ["ORCA_USER_PROFILES"] = str(data_dir / "user_profiles")  # the user's own presets and filament copies
    mine = _profiles(data_dir)
    if (mine / VENDOR).is_dir() and not (orca.REPO_PROFILES / VENDOR).is_dir():
        os.environ.setdefault("ORCASLICER_PROFILES", str(mine))
        write_presets(mine)  # an update may bring newer ones
    exe = _own_orca(data_dir)
    if exe:
        os.environ.setdefault("ORCASLICER_PATH", str(exe))


def orca_path() -> Path | None:
    try:
        return orca.find_exe()
    except orca.OrcaError:
        return None


def profiles_ready() -> bool:
    exe = orca_path()
    try:
        # without OrcaSlicer the profiles can still be there; the exe only matters for the last fallback
        root = orca.profiles_root(exe or Path("orca-slicer.exe"))
        return bool(orca.list_profiles(root, VENDOR, "process", defaults.balanced()))
    except (orca.OrcaError, OSError, ValueError):
        return False


def _version() -> str:
    return hashlib.sha256(json.dumps(MANIFEST, sort_keys=True).encode()).hexdigest()


def stale(data_dir: Path) -> bool:
    """Downloaded for an older list than this version's (the old ones keep working until the new ones are in)."""
    try:
        return (_profiles(data_dir) / "version").read_text(encoding="utf-8") != _version()
    except OSError:
        return False  # nothing we downloaded


def write_presets(root: Path) -> None:
    """PrintEase 3D's own process presets (small files that inherit OrcaSlicer's)."""
    dest = root / VENDOR / "process" / defaults.PRESET_TAG
    dest.mkdir(parents=True, exist_ok=True)
    for f in (HERE / "presets").glob("*.json"):
        shutil.copyfile(f, dest / f.name)


def download_profiles(data_dir: Path, client: httpx.Client, progress: Callable[[float], None] = lambda f: None) -> None:
    """All files land in a new folder that replaces the old one only when every hash is right."""
    new, final = data_dir / "orca-profiles.new", _profiles(data_dir)
    shutil.rmtree(new, ignore_errors=True)
    done = 0
    lock = threading.Lock()

    def one(item: tuple[str, dict]) -> None:
        nonlocal done
        rel, want = item
        r = client.get(RAW + quote(rel), timeout=30)
        if r.status_code != 200:
            raise SetupError(f"{OFFLINE} (HTTP {r.status_code})")
        if hashlib.sha256(r.content).hexdigest() != want["sha256"]:
            raise SetupError("A downloaded profile was not what we expected, so it was not used. Try again later.")
        f = new / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(r.content)
        with lock:
            done += 1
            progress(done / len(MANIFEST["files"]))

    try:
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(one, MANIFEST["files"].items()))
        write_presets(new)
        (new / "version").write_text(_version(), encoding="utf-8")
        shutil.rmtree(final, ignore_errors=True)
        new.rename(final)
    except httpx.HTTPError as e:
        raise SetupError(OFFLINE) from e
    finally:
        shutil.rmtree(new, ignore_errors=True)


def download_orca(data_dir: Path, client: httpx.Client, progress: Callable[[float], None] = lambda f: None) -> None:
    if os.name != "nt" or platform.machine().upper() not in ORCA_ZIPS:
        raise SetupError("Install OrcaSlicer from orcaslicer.com, then press Try again.")
    name, sha, size = ORCA_ZIPS[platform.machine().upper()]
    if shutil.disk_usage(data_dir).free < size * 5:
        raise SetupError("Not enough free disk space: about 1 GB is needed.")
    part, new, final = data_dir / "orcaslicer.zip", data_dir / "orcaslicer.new", data_dir / "orcaslicer"
    try:
        h, got = hashlib.sha256(), 0
        with client.stream("GET", RELEASE + name, timeout=60) as r, part.open("wb") as out:
            if r.status_code != 200:
                raise SetupError(f"{OFFLINE} (HTTP {r.status_code})")
            for block in r.iter_bytes(1 << 20):
                h.update(block)
                got += len(block)
                out.write(block)
                progress(min(0.9, 0.9 * got / size))
        if h.hexdigest() != sha:
            raise SetupError("The OrcaSlicer download was damaged, so it was not used. Try again.")
        shutil.rmtree(new, ignore_errors=True)
        with zipfile.ZipFile(part) as z:
            z.extractall(new)
        shutil.rmtree(final, ignore_errors=True)
        new.rename(final)
        progress(1.0)
    except httpx.HTTPError as e:
        raise SetupError(OFFLINE) from e
    finally:
        part.unlink(missing_ok=True)
        shutil.rmtree(new, ignore_errors=True)


class Preparer:
    """Runs the downloads once in a thread and keeps what the page shows."""

    def __init__(self, data_dir: Path, client: Callable[[], httpx.Client] | None = None) -> None:
        self.data_dir = data_dir
        self._client = client or (lambda: httpx.Client(follow_redirects=True))
        self._lock = threading.Lock()
        self._running = False
        self._step = ""
        self._progress = 0.0
        self._error = ""

    def status(self) -> dict:
        return {"orca": orca_path() is not None, "profiles": profiles_ready(), "running": self._running,
                "step": self._step, "progress": round(self._progress, 3), "error": self._error}

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running, self._error, self._progress = True, "", 0.0
        threading.Thread(target=self.run, name="setup-tools", daemon=True).start()

    def _set(self, f: float) -> None:
        self._progress = f

    def run(self) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            with self._client() as c:
                if not profiles_ready() or stale(self.data_dir):
                    self._step = "profiles"
                    download_profiles(self.data_dir, c, self._set)
                    activate(self.data_dir)
                if orca_path() is None:
                    self._step, self._progress = "orca", 0.0
                    download_orca(self.data_dir, c, self._set)
                    activate(self.data_dir)
        except SetupError as e:
            self._error = str(e)
        except Exception as e:  # noqa: BLE001 - the page must hear about it
            log.exception("setup step failed")
            self._error = f"Something went wrong: {e}"
        finally:
            self._running, self._step = False, ""
