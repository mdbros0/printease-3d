"""The print queue ("Up next"): jobs lined up to start one after another. Nothing here starts a print: a person
taps Start next, confirms in the start screen, and the app removes the entry once it has started."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import PurePosixPath

_EDITABLE = {"position", "slot_map", "timelapse", "bed_level"}


def _slot_map(v) -> list[dict]:
    if v is None:
        return []
    ok = isinstance(v, list) and all(
        isinstance(m, dict) and set(m) == {"t", "canvas_id", "tray_id"}
        and all(isinstance(m[k], int) and not isinstance(m[k], bool) for k in m) and 0 <= m["tray_id"] <= 3 and m["t"] >= 0
        for m in v)
    if not ok:
        raise ValueError("slot_map must list {t, canvas_id, tray_id} with tray_id 0 to 3")
    return v


def _flag(v, name: str) -> bool:
    if not isinstance(v, bool):
        raise ValueError(f"{name} must be true or false")
    return v


class PrintQueue:
    def __init__(self, db, library) -> None:
        self.db = db
        self.library = library

    def _rows(self):
        return self.db.execute("select id, position, slice_id, filename, slot_map_json, timelapse, bed_level, label, added "
                               "from queue order by position, id").fetchall()

    def _row(self, r) -> dict:
        out = {"id": r[0], "position": r[1], "slice_id": r[2], "filename": r[3], "slot_map": json.loads(r[4] or "[]"),
               "timelapse": bool(r[5]), "bed_level": bool(r[6]), "label": r[7], "added": r[8],
               "estimated_time": None, "filament_g": None, "model_id": None, "plate": None}
        sl = self.library.get_slice(r[2]) if r[2] else None
        if sl:
            st = sl.get("stats") or {}
            out.update(estimated_time=st.get("estimated_time"), filament_g=st.get("filament_g"),
                       model_id=sl["model_id"], plate=sl["plate"])
        return out

    def list(self) -> list[dict]:
        return [self._row(r) for r in self._rows()]

    def get(self, qid: int) -> dict:
        for r in self._rows():
            if r[0] == qid:
                return self._row(r)
        raise KeyError(qid)

    def next_label(self) -> str | None:
        r = self.db.execute("select label from queue order by position, id limit 1").fetchone()
        return r[0] if r else None

    def add(self, slice_id: str | None = None, filename: str | None = None, slot_map=None,
            timelapse: bool = False, bed_level: bool = True, label: str | None = None) -> dict:
        if bool(slice_id) == bool(filename):
            raise ValueError("give either a slice or a file on the printer")
        if slice_id:
            sl = self.library.get_slice(slice_id)
            if sl is None:
                raise KeyError(slice_id)
            if sl["status"] != "done":
                raise ValueError("this slice is not finished")
            model = self.library.get(sl["model_id"])
            default = f"{model['name'] if model else 'Slice'} · plate {sl['plate']}"
        else:
            if not isinstance(filename, str) or "/" in filename or "\\" in filename or not filename.endswith(".gcode"):
                raise ValueError("filename must be a .gcode file name on the printer")
            default = PurePosixPath(filename).stem
        if label is not None and (not isinstance(label, str) or not 1 <= len(label.strip()) <= 80):
            raise ValueError("the label must be 1 to 80 characters")
        pos = self.db.execute("select coalesce(max(position), -1) + 1 from queue").fetchone()[0]
        cur = self.db.execute(
            "insert into queue (position, slice_id, filename, slot_map_json, timelapse, bed_level, label, added) values (?,?,?,?,?,?,?,?)",
            (pos, slice_id, filename, json.dumps(_slot_map(slot_map)), int(_flag(timelapse, "timelapse")),
             int(_flag(bed_level, "bed_level")), (label or default).strip(), datetime.now().isoformat(timespec="seconds")))
        return self.get(cur.lastrowid)

    def update(self, qid: int, **changes) -> dict:
        bad = set(changes) - _EDITABLE
        if bad:
            raise ValueError(f"cannot change: {', '.join(sorted(bad))}")
        self.get(qid)
        if "slot_map" in changes:
            self.db.execute("update queue set slot_map_json=? where id=?", (json.dumps(_slot_map(changes["slot_map"])), qid))
        for k in ("timelapse", "bed_level"):
            if k in changes:
                self.db.execute(f"update queue set {k}=? where id=?", (int(_flag(changes[k], k)), qid))
        if "position" in changes:
            to = changes["position"]
            if isinstance(to, bool) or not isinstance(to, int):
                raise ValueError("position must be a whole number")
            ids = [r[0] for r in self._rows()]
            ids.remove(qid)
            ids.insert(max(0, min(to, len(ids))), qid)
            for n, i in enumerate(ids):
                self.db.execute("update queue set position=? where id=?", (n, i))
        return self.get(qid)

    def delete(self, qid: int) -> None:
        self.get(qid)
        self.db.execute("delete from queue where id=?", (qid,))
