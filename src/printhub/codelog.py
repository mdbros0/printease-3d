"""Passive status-code logger: records every NEW sub_status value and each (state, sub_status)
transition to a size-capped JSONL file in data/, so unverified codes (2077, 2505, ...) get
captured during the next real print. Reads only states the link already publishes."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from .cc2.state import PrinterState, sub_status_name

log = logging.getLogger(__name__)
MAX_BYTES = 256 * 1024


class CodeLogger:
    def __init__(self, path: Path, max_bytes: int = MAX_BYTES) -> None:
        self.path, self.max_bytes = Path(path), max_bytes
        self._seen: set = set()
        self._last: tuple | None = None
        for p in (self.path.with_name(self.path.name + ".1"), self.path):
            try:
                for line in p.read_text(encoding="utf-8").splitlines():
                    r = json.loads(line)
                    if r.get("kind") == "new_code":
                        self._seen.add(r["code"])
            except (OSError, ValueError, KeyError):
                pass

    def feed(self, s: PrinterState, now: datetime) -> None:
        if not s.online:
            self._last = None
            return
        key = (s.state, s.sub_state)
        if key == self._last:
            return
        prev, self._last = self._last, key
        rows = []
        base = {"t": now.isoformat(timespec="seconds"), "code": s.sub_state, "name": sub_status_name(s.sub_state),
                "state": s.state, "progress": s.progress}
        if s.sub_state is not None and s.sub_state not in self._seen:
            self._seen.add(s.sub_state)
            rows.append({**base, "kind": "new_code"})
        rows.append({**base, "kind": "transition", "prev_code": prev[1] if prev else None,
                     "prev_state": prev[0] if prev else None})
        self._write(rows)

    def _write(self, rows: list[dict]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists() and self.path.stat().st_size >= self.max_bytes:
                self.path.replace(self.path.with_name(self.path.name + ".1"))  # keep one older file
            with self.path.open("a", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(r) + "\n")
        except OSError:
            log.warning("could not write the status-code log", exc_info=True)
