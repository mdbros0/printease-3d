"""Local copies of G-code PrintEase 3D uploaded to the printer, so the live layer view can read the
printing file without downloading it while the printer is busy. Keyed by printer file name;
only the newest `keep` copies are kept."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path

log = logging.getLogger(__name__)


class GcodeStore:
    def __init__(self, root: Path, keep: int = 40):
        self.root = Path(root)
        self.keep = keep

    def _key(self, name: str) -> str:
        return hashlib.sha256(name.encode("utf-8")).hexdigest()[:32]

    def put(self, name: str, data: bytes) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        key = self._key(name)
        path = self.root / f"{key}.gcode"
        tmp = self.root / f"{key}.gcode.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, path)
        meta = {"name": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                "stored_at": time.time_ns()}
        side_tmp = self.root / f"{key}.json.tmp"
        side_tmp.write_text(json.dumps(meta), encoding="utf-8")
        os.replace(side_tmp, self.root / f"{key}.json")
        self._prune()
        return path

    def get(self, name: str) -> tuple[Path, str] | None:
        key = self._key(name)
        path, side = self.root / f"{key}.gcode", self.root / f"{key}.json"
        try:
            meta = json.loads(side.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if meta.get("name") != name or not path.is_file():
            return None
        return path, meta["sha256"]

    def _prune(self) -> None:
        entries = []
        for side in self.root.glob("*.json"):
            try:
                entries.append((json.loads(side.read_text(encoding="utf-8"))["stored_at"], side))
            except (OSError, ValueError, KeyError):
                entries.append((0, side))
        entries.sort()
        for _, side in entries[:max(0, len(entries) - self.keep)]:
            try:
                side.with_suffix(".gcode").unlink(missing_ok=True)
                side.unlink(missing_ok=True)
            except OSError as e:
                log.warning("could not prune %s: %s", side, e)
