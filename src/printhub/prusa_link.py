"""This PC's handler for prusaslicer://login links, so signing in to Prusa ends with one click.

The app borrows these links from PrusaSlicer while a sign-in is under way (borrow) and then gives them back.
To keep them for good (current Windows user only):   python -m printhub.prusa_link --register
Undo:                                        python -m printhub.prusa_link --unregister
Windows then runs:                           pythonw -m printhub.prusa_link <data dir> <link>
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import httpx

from . import prusa

KEY = r"Software\Classes\prusaslicer"


def handle(data_dir: Path, link: str, client: httpx.AsyncClient | None = None) -> tuple[bool, str]:
    """(signed in?, what to tell the person). Only acts on a sign-in that PrintEase 3D started recently."""
    verifier = prusa.pending(data_dir)
    if not verifier:
        return False, "PrintEase 3D was not waiting for a sign-in. Press Start sign-in in PrintEase 3D and try again."

    async def go() -> None:
        c = client or httpx.AsyncClient()
        async with c:
            await prusa.finish_sign_in(c, data_dir, link, verifier)

    try:
        asyncio.run(go())
    except prusa.PrusaError as e:
        return False, str(e)
    prusa.clear_pending(data_dir)
    give_back(data_dir)
    return True, "Signed in. PrintEase 3D can now download from Printables, on your phone too."


def command(data_dir: Path) -> str:
    exe = Path(sys.executable).with_name("pythonw.exe")
    return f'"{exe}" -m printhub.prusa_link "{data_dir}" "%1"'


def register(data_dir: Path) -> None:
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "URL:PrintEase 3D Prusa sign-in")
        winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY + r"\shell\open\command") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, command(data_dir))


def unregister() -> None:
    import winreg
    for sub in (r"\shell\open\command", r"\shell\open", r"\shell", ""):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY + sub)
        except FileNotFoundError:
            pass


def current() -> str | None:
    """The command Windows runs for these links now (this user's setting only)."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY + r"\shell\open\command") as k:
            return str(winreg.QueryValueEx(k, "")[0]) or None
    except OSError:
        return None


def other_program(data_dir: Path) -> bool:
    """Another program (PrusaSlicer) opens these links now, for this user or for everyone on the PC."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"prusaslicer\shell\open\command") as k:
            return str(winreg.QueryValueEx(k, "")[0]) not in ("", command(data_dir))
    except OSError:
        return False


def _set_command(value: str) -> None:
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY + r"\shell\open\command") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, value)


def _before(data_dir: Path) -> Path:
    return data_dir / "prusa_link_before.json"


def is_ours(data_dir: Path) -> bool:
    return sys.platform == "win32" and current() == command(data_dir)


def borrow(data_dir: Path) -> None:
    """Take the links over for one sign-in, remembering whose they were."""
    if is_ours(data_dir):
        return  # kept for good, or already borrowed
    before = current()
    _before(data_dir).write_text(json.dumps({"command": before}), encoding="utf-8")
    if before:
        _set_command(command(data_dir))
    else:
        register(data_dir)


def give_back(data_dir: Path) -> None:
    """Undo borrow(); nothing to do when the links were not borrowed."""
    f = _before(data_dir)
    try:
        before = json.loads(f.read_text(encoding="utf-8")).get("command")
    except (OSError, ValueError, AttributeError):
        return
    if is_ours(data_dir):  # else another program has claimed them since: leave that alone
        if before:
            _set_command(before)
        else:
            unregister()
    f.unlink(missing_ok=True)


def main(argv: list[str]) -> None:
    if argv[:1] == ["--register"]:
        from orcaslicer_mcp.paths import data_dir as default_dir
        data_dir = Path(argv[1]) if len(argv) > 1 else default_dir()
        register(data_dir.resolve())
    elif argv[:1] == ["--unregister"]:
        unregister()
    elif len(argv) == 2:
        ok, message = handle(Path(argv[0]), argv[1])
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "PrintEase 3D", 0x40 if ok else 0x30)


if __name__ == "__main__":
    main(sys.argv[1:])
