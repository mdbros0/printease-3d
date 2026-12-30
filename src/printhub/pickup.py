"""Adds a model the person downloads in their own browser, on the PC this app runs on.

Model sites want a real, signed-in browser for downloads, and people have one. After "Open on <site>" is pressed,
new .3mf/.stl/.zip files in the Downloads folder are copied into the library. It only looks while that page asks, for
a quarter of an hour at most, only at files that arrive after the press, and it leaves the downloads where they are.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

WINDOW_S = 900
TYPES = (".3mf", ".stl", ".zip")
_DOWNLOADS = "{374DE290-123F-4565-9164-39C4925E467B}"  # Windows' id of the Downloads folder, which can be moved


def downloads_folder() -> Path | None:
    p = Path.home() / "Downloads"
    if sys.platform == "win32":
        import os
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                p = Path(os.path.expandvars(winreg.QueryValueEx(k, _DOWNLOADS)[0]))
        except OSError:
            pass
    return p if p.is_dir() else None


class Pickup:
    def __init__(self, folder: Path, source: str, model_id: str, clock=time.monotonic) -> None:
        self.folder, self.source, self.model_id, self.clock = folder, source, model_id, clock
        self.until = clock() + WINDOW_S
        self.added: list[str] = []      # library ids
        self.skipped: list[str] = []    # file names without a usable model
        self._done = self._files()      # what was there before is never touched
        self._last: dict[str, tuple[int, int]] = {}

    @property
    def active(self) -> bool:
        return self.clock() < self.until

    def _files(self) -> dict[str, tuple[int, int]]:
        out = {}
        try:
            for f in self.folder.iterdir():
                if f.suffix.lower() in TYPES and f.is_file():
                    st = f.stat()
                    out[f.name] = (st.st_mtime_ns, st.st_size)
        except OSError:  # the folder or a file went away while looking
            pass
        return out

    def ready(self) -> list[Path]:
        """New files whose size has not changed since the last look, each reported once."""
        now = self._files() if self.active else {}
        new = {n: s for n, s in now.items() if self._done.get(n) != s and s[1] > 0}
        out = [n for n, s in new.items() if self._last.get(n) == s]
        self._last = new
        self._done.update({n: new[n] for n in out})
        return [self.folder / n for n in out]
