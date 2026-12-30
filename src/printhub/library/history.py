"""Print history: one `prints` row per print, kept from the printer's published states.

The recorder is fed every state (HistoryRecorder.feed) and every notification event with its
camera frame (on_event). A print is open from the first printing/paused state with a file name
until the printer leaves those states while online. Going offline never closes a row."""

from __future__ import annotations

import json
import logging
import math
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from ..cc2.state import PrinterState
from ..db import now_iso

log = logging.getLogger(__name__)

ACTIVE = ("printing", "paused")
NOTE_TTL_S = 15 * 60
MAX_STEP_MM = 1000  # a bigger jump of the extruder counter is a reset, not filament
SNAPSHOT_KINDS = ("first_layer_done", "finished")
OUTCOME_TAGS = ("stringing", "warping", "adhesion", "layer_shift", "under_extrusion", "blobs", "spaghetti", "other")
NOTE_MAX = 500


def used_grams(mm: float, diameter: float = 1.75, density: float = 1.24) -> float:
    return mm * math.pi * (diameter / 2) ** 2 * density / 1000


def _loads(s: str | None):
    return json.loads(s) if s else None


class HistoryRecorder:
    def __init__(self, db, library, data_dir: Path) -> None:
        self.db = db
        self.library = library
        self.dir = Path(data_dir) / "history"
        self.on_finished: list[Callable[[dict], Awaitable[None]]] = []
        self._note: tuple[str, list[dict], float] | None = None
        self._started_up = False
        self._open: dict | None = None  # id, filename, progress, trays, used_mm, last_mm
        self._last_id: int | None = None

    def note_start(self, filename: str, slot_map: list[dict]) -> None:
        self._note = (filename, list(slot_map), time.monotonic())
        o = self._open  # the print may already be open if the printer reported it before the reply
        if o and o["filename"] == filename and not o["has_slot_map"]:
            o["has_slot_map"] = True
            self.db.execute("update prints set slot_map_json=? where id=?", (json.dumps(slot_map), o["id"]))

    def forget_note(self) -> None:
        self._note = None

    def current(self) -> dict | None:
        o = self._open
        return None if o is None else {"id": o["id"], "filename": o["filename"],
                                       "used_g": round(used_grams(o["used_mm"]), 1)}

    # ---- state feed

    async def feed(self, s: PrinterState) -> None:
        if not s.online:
            return
        if not self._started_up:
            self._started_up = True
            self._recover(s)
        o = self._open
        if o is not None and s.state in ACTIVE and s.filename and s.filename != o["filename"]:
            await self._close(s, result="unknown")  # a different file: the old print ended unseen
            o = None
        if o is None:
            if s.state in ACTIVE and s.filename:
                o = self._insert(s)
            else:
                return
        elif s.state not in ACTIVE:
            await self._close(s)
            return
        changed = False
        if s.progress is not None and s.progress > o["progress"]:
            o["progress"], changed = int(s.progress), True
        if s.layer:                                   # kept in memory only: the layer reached tells a finished print from a stopped one
            o["layer"] = max(o.get("layer", 0), int(s.layer))
        if s.total_layers:
            o["total"] = int(s.total_layers)
        if s.sub_state == 2077:                       # the printer's own "completed", seen before it drops to idle at 0%
            o["finished"] = True
        if s.active_tray is not None and s.active_tray[1] not in o["trays"]:
            o["trays"].append(s.active_tray[1])
            changed = True
        if s.extruder_mm is not None:
            last = o["last_mm"]
            if last is not None and 0 < s.extruder_mm - last < MAX_STEP_MM:
                o["used_mm"] += s.extruder_mm - last
                changed = True
            o["last_mm"] = s.extruder_mm
        if changed:
            self._save(o)

    def _recover(self, s: PrinterState) -> None:
        rows = self.db.execute("select id, printer_filename, progress, trays_seen_json, used_mm, slot_map_json from prints "
                               "where ended is null order by id").fetchall()
        for i, (pid, fn, progress, trays, mm, smj) in enumerate(rows):
            last = i == len(rows) - 1
            if last and s.state in ACTIVE and s.filename == fn:
                self._open = {"id": pid, "filename": fn, "progress": progress or 0,
                              "trays": _loads(trays) or [], "used_mm": mm or 0.0, "last_mm": s.extruder_mm,
                              "has_slot_map": bool(smj)}
                self._last_id = pid
            else:
                self.db.execute("update prints set ended=?, result='unknown' where id=?", (now_iso(), pid))
                self._ask_unseen({"id": pid, "trays": _loads(trays) or [], "used_mm": mm or 0.0})

    def _insert(self, s: PrinterState) -> dict:
        slice_row = self.library.slice_by_printer_filename(s.filename)
        slot_map = None
        if self._note and self._note[0] == s.filename and time.monotonic() - self._note[2] < NOTE_TTL_S:
            slot_map = self._note[1]
        cur = self.db.execute(
            "insert into prints (slice_id, printer_filename, started, result, progress, slot_map_json, "
            "trays_seen_json, used_mm) values (?,?,?,?,?,?,?,0)",
            (slice_row["id"] if slice_row else None, s.filename, now_iso(), "printing", 0,
             None if slot_map is None else json.dumps(slot_map), "[]"))
        self._open = {"id": cur.lastrowid, "filename": s.filename, "progress": 0, "trays": [],
                      "used_mm": 0.0, "last_mm": s.extruder_mm,
                      "has_slot_map": slot_map is not None}
        self._last_id = cur.lastrowid
        return self._open

    def _save(self, o: dict) -> None:
        self.db.execute("update prints set progress=?, trays_seen_json=?, used_mm=? where id=?",
                        (o["progress"], json.dumps(o["trays"]), o["used_mm"], o["id"]))

    async def _close(self, s: PrinterState, result: str | None = None) -> None:
        """Close the open row. `result` 'unknown' (we missed how it ended) never runs on_finished."""
        o, self._open = self._open, None
        if result is None:
            # The CC2 goes printing -> idle with progress 100 and never reports "completed"; the last
            # progress seen while printing can still be 99, so the closing state's progress counts too.
            # The printer can also go straight to "composing the timelapse" with progress 0 and no state, so a print that
            # reached its last layer counts as finished too (a Benchy that printed all 240 layers was recorded as cancelled).
            reached_end = bool(o.get("total")) and o.get("layer", 0) >= o["total"]
            done = o.get("finished") or s.state == "completed" or o["progress"] >= 100 or (s.state == "idle" and (s.progress or 0) >= 100) or reached_end
            result = "completed" if done else "cancelled"
        self._save(o)
        self.db.execute("update prints set ended=?, result=?, grams_json=? where id=?",
                        (now_iso(), result, json.dumps({"used_g": round(used_grams(o["used_mm"]), 2)}), o["id"]))
        if result == "unknown":
            self._ask_unseen(o)
            return
        row = self.get(o["id"])
        for cb in list(self.on_finished):
            try:
                await cb(row)
            except Exception:  # noqa: BLE001 - one subscriber must not stop the recorder
                log.warning("print-finished callback failed", exc_info=True)

    def _ask_unseen(self, o: dict) -> None:
        """A print that ended unseen: never auto-deduct, but ask (spec 5.7) with the measured grams."""
        used = round(used_grams(o["used_mm"]), 2)
        if used <= 0:
            return
        trays = o["trays"]
        if not trays:
            return
        suggested = {str(t): round(used / len(trays), 2) for t in trays}
        self.db.execute("update prints set grams_json=?, deduction='needs_confirm' where id=?",
                        (json.dumps({"used_g": used, "suggested": suggested}), o["id"]))

    # ---- snapshots

    async def on_event(self, event, snapshot: bytes | None) -> None:
        if event.kind not in SNAPSHOT_KINDS or not snapshot:
            return
        pid = self._open["id"] if self._open else self._last_id
        if pid is None:
            return
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{pid}-{event.kind}.jpg").write_bytes(snapshot)
        r = self.db.execute("select snapshots_json from prints where id=?", (pid,)).fetchone()
        kinds = _loads(r[0]) if r and r[0] else []
        if event.kind not in kinds:
            kinds.append(event.kind)
            self.db.execute("update prints set snapshots_json=? where id=?", (json.dumps(kinds), pid))

    def snapshot_path(self, pid: int, kind: str) -> Path | None:
        if kind not in SNAPSHOT_KINDS:
            return None
        p = self.dir / f"{pid}-{kind}.jpg"
        return p if p.is_file() else None

    # ---- reading

    _COLS = ("id, slice_id, printer_filename, started, ended, result, progress, slot_map_json, "
             "trays_seen_json, used_mm, grams_json, deduction, snapshots_json, "
             "o.outcome, o.tags_json, o.note, o.updated")
    _FROM = "prints left join print_outcomes o on o.print_id = prints.id"

    def _row(self, r) -> dict:
        return {"id": r[0], "slice_id": r[1], "filename": r[2], "started": r[3], "ended": r[4],
                "result": r[5], "progress": r[6], "slot_map": _loads(r[7]) or [],
                "trays_seen": _loads(r[8]) or [], "used_mm": r[9] or 0.0,
                "used_g": round(used_grams(r[9] or 0.0), 1), "grams": _loads(r[10]),
                "deduction": r[11], "snapshots": _loads(r[12]) or [],
                "outcome": None if r[13] is None else
                {"outcome": r[13], "tags": _loads(r[14]) or [], "note": r[15], "updated": r[16]}}

    def get(self, pid: int) -> dict | None:
        r = self.db.execute(f"select {self._COLS} from {self._FROM} where id=?", (pid,)).fetchone()
        return self._row(r) if r else None

    @property
    def last_id(self) -> int | None:
        """The print open now, else the last one closed."""
        return self._last_id

    def set_outcome(self, pid: int, outcome: str, tags: list[str], note: str) -> dict:
        """Rate a closed print. KeyError: no such print; ValueError: still printing, or bad input."""
        row = self.get(pid)
        if row is None:
            raise KeyError(pid)
        if row["ended"] is None:
            raise ValueError("still printing")
        if outcome not in ("good", "problem"):
            raise ValueError(f"outcome must be good or problem, not {outcome!r}")
        bad = [t for t in tags if t not in OUTCOME_TAGS]
        if bad:
            raise ValueError(f"unknown tags: {', '.join(bad)}")
        if len(note) > NOTE_MAX:
            raise ValueError(f"the note is longer than {NOTE_MAX} characters")
        tags = [] if outcome == "good" else list(dict.fromkeys(tags))
        o = {"outcome": outcome, "tags": tags, "note": note.strip(), "updated": now_iso()}
        self.db.execute("insert into print_outcomes (print_id, outcome, tags_json, note, updated) values (?,?,?,?,?) "
                        "on conflict(print_id) do update set outcome=excluded.outcome, tags_json=excluded.tags_json, "
                        "note=excluded.note, updated=excluded.updated",
                        (pid, outcome, json.dumps(tags), o["note"], o["updated"]))
        return o

    def clear_outcome(self, pid: int) -> None:
        self.db.execute("delete from print_outcomes where print_id=?", (pid,))

    def counts(self) -> dict[str, tuple[int, float | None]]:
        """Per printer file: how many prints PrintEase 3D saw and when the latest started (epoch s)."""
        from datetime import datetime
        out: dict[str, tuple[int, float | None]] = {}
        for name, n, last in self.db.execute(
                "select printer_filename, count(*), max(started) from prints group by printer_filename"):
            try:
                ts = datetime.fromisoformat(last).timestamp()
            except (TypeError, ValueError):
                ts = None
            out[name] = (n, ts)
        return out

    def recent(self, limit: int = 50) -> list[dict]:
        rows = self.db.execute(f"select {self._COLS} from {self._FROM} order by id desc limit ?", (limit,))
        return [self._row(r) for r in rows]
