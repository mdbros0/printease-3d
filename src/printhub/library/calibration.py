"""Calibration values per filament: every change to flow, pressure advance, max volumetric speed or nozzle temperature
of one of the user's own copies is logged with the date and an optional note ("flow test", "PA tower")."""

from __future__ import annotations

from datetime import date

from .. import defaults
from . import filament_edit

CAL_FIELDS = ("flow", "pa", "max_flow", "nozzle")
# save_filament_calibration's argument names -> field ids
ARGS = {"flow": "flow", "pressure_advance": "pa", "max_flow": "max_flow", "nozzle_temp": "nozzle"}
NOTE_MAX = 200


class CalibrationLog:
    def __init__(self, db) -> None:
        self.db = db

    def record(self, filament: str, before: dict | None, after: dict, note: str = "") -> None:
        note = (note or "")[:NOTE_MAX]
        today = date.today().isoformat()
        for k in CAL_FIELDS:
            v = after.get(k)
            if v is not None and (before or {}).get(k) != v:
                self.db.execute("insert into calibration_log (filament, key, value, note, on_date) values (?,?,?,?,?)",
                                (filament, k, v, note, today))

    def list(self, filament: str) -> list[dict]:
        return [{"id": r[0], "key": r[1], "value": r[2], "note": r[3], "on_date": r[4]} for r in self.db.execute(
            "select id, key, value, note, on_date from calibration_log where filament=? order by id desc", (filament,))]

    def export(self) -> list[dict]:
        return [{"filament": r[0], "key": r[1], "value": r[2], "note": r[3], "on_date": r[4]} for r in self.db.execute(
            "select filament, key, value, note, on_date from calibration_log order by id")]

    def restore(self, items: list) -> int:
        """Add the file's entries that aren't here yet (same filament, value and date)."""
        n = 0
        for e in items:
            try:
                row = (str(e["filament"])[:120], str(e["key"]), float(e["value"]), str(e.get("note") or "")[:NOTE_MAX],
                       str(e["on_date"])[:10])
            except (KeyError, TypeError, ValueError):
                continue
            if row[1] not in CAL_FIELDS or self.db.execute(
                    "select 1 from calibration_log where filament=? and key=? and value=? and on_date=?",
                    (row[0], row[1], row[2], row[4])).fetchone():
                continue
            self.db.execute("insert into calibration_log (filament, key, value, note, on_date) values (?,?,?,?,?)", row)
            n += 1
        return n

    def forget(self, filament: str) -> None:
        """Drop a deleted copy's log, so a new copy with the same name starts clean."""
        self.db.execute("delete from calibration_log where filament=?", (filament,))

    def rename(self, old: str, new: str) -> None:
        self.db.execute("update calibration_log set filament=? where filament=?", (new, old))

    def save(self, filament: str, values: dict, note: str = "") -> dict:
        """Write calibration results to the user's copy of `filament`, creating the copy if there is none yet."""
        if not values:
            raise filament_edit.FilamentError("give at least one of flow, pressure_advance, max_flow, nozzle_temp")
        if filament_edit.is_user(filament):
            name = filament
        else:
            mine = filament + defaults.copy_suffix()
            name = mine if filament_edit.is_user(mine) else None
        before = filament_edit.get(name)["values"] if name else filament_edit.get(filament)["values"]
        out = filament_edit.update(name, values) if name else filament_edit.create(filament, None, values)
        self.record(out["name"], before, out["values"], note)
        return {"profile": out, "log": self.list(out["name"])}
