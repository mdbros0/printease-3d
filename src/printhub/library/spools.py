"""Filament spools: which spool sits in which slot, grams taken off per print, low-spool warning."""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Awaitable, Callable

from orcaslicer_mcp import orca

from ..cc2.state import Slot
from ..db import now_iso
from ..events import Event

log = logging.getLogger(__name__)

LOW_G = 150
COLOUR_MISMATCH = 60
_COLS = "id, name, material, colour, start_g, remaining_g, tray_id, archived, created"


def _distance(a: str, b: str) -> float:
    ra, rb = orca._hex_rgb(a), orca._hex_rgb(b)
    return sum(((x - y) * 255) ** 2 for x, y in zip(ra, rb)) ** 0.5


def _norm(c: str) -> str:
    try:
        orca._hex_rgb(c)  # validates
        int(c.strip().lstrip("#")[:6], 16)
    except (orca.OrcaError, ValueError, AttributeError):
        raise ValueError(f"colour {c!r} is not #RRGGBB") from None
    return "#" + c.strip().lstrip("#")[:6].upper()


class SpoolsExist(ValueError):
    """Import refused: the spool list is not empty."""


def _check(name, material, colour, start_g, remaining_g, tray_id) -> tuple[str, str, str]:
    name, material = (str(name) if name is not None else "").strip(), (str(material) if material is not None else "").strip()
    if not name or not material:
        raise ValueError("a spool needs a name and a material")
    nums = (start_g,) if remaining_g is None else (start_g, remaining_g)
    if any(isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n) for n in nums):
        raise ValueError("weights must be numbers of grams")
    if start_g <= 0 or (remaining_g is not None and remaining_g < 0):
        raise ValueError("weights must be positive")
    if tray_id is not None and (isinstance(tray_id, bool) or not isinstance(tray_id, int)):
        raise ValueError("tray_id must be a slot number")
    return name, material, _norm(colour)


def _scale(d: dict[int, float] | None, f: float) -> dict[int, float] | None:
    return None if d is None else {k: round(v * f, 2) for k, v in d.items()}


def grams_by_tray(row: dict, slice_row: dict | None, detail: dict | None
                  ) -> tuple[dict[int, float] | None, dict[int, float] | None]:
    """(certain split, suggested split when uncertain). Cancelled prints scale by progress."""
    f = (row.get("progress") or 0) / 100 if row.get("result") == "cancelled" else 1.0
    per_tool = ((slice_row or {}).get("stats") or {}).get("filament_g_per_tool") or []
    slot_map = {m["t"]: m["tray_id"] for m in row.get("slot_map") or []}
    seen = list(row.get("trays_seen") or [])
    if per_tool and slot_map:
        out: dict[int, float] = {}
        ok = True
        for t, g in enumerate(per_tool):
            if g <= 0:
                continue
            if t not in slot_map:
                ok = False
                break
            out[slot_map[t]] = out.get(slot_map[t], 0.0) + g
        if ok and out:
            return _scale(out, f), None
    total = (detail or {}).get("total_filament_used")
    colours = (detail or {}).get("color_map") or []
    measured = False  # used_g is already what was extruded, so it is never prorated
    if not isinstance(total, (int, float)):
        measured = not per_tool
        total = row.get("used_g") if not per_tool else sum(per_tool)
    if detail is not None and len(colours) == 1 and len(seen) == 1 and isinstance(total, (int, float)) and total > 0:
        return _scale({seen[0]: float(total)}, 1.0 if measured else f), None
    suggested = None
    if len(seen) == 1 and isinstance(total, (int, float)) and total > 0:
        suggested = {seen[0]: float(total)}
        if measured:
            return None, _scale(suggested, 1.0)
    elif per_tool and seen:
        order = [c["t"] for c in colours if isinstance(c, dict) and "t" in c] or list(range(len(per_tool)))
        suggested = {}
        for i, t in enumerate(order):
            if i < len(seen) and t < len(per_tool) and per_tool[t] > 0:
                suggested[seen[i]] = suggested.get(seen[i], 0.0) + per_tool[t]
    return None, _scale(suggested or None, f)


class Spools:
    def __init__(self, db, notify: Callable[[Event], Awaitable[None]], slice_of: Callable[[dict], dict | None] | None = None,
                 detail: Callable[[str], Awaitable[dict | None]] | None = None) -> None:
        self.db = db
        self.notify = notify
        self.slice_of = slice_of  # print row -> its slice row (or None)
        self.detail = detail    # async filename -> printer file detail (1046) or None

    @staticmethod
    def _row(r) -> dict:
        return {"id": r[0], "name": r[1], "material": r[2], "colour": r[3], "start_g": r[4],
                "remaining_g": r[5], "tray_id": r[6], "archived": bool(r[7]), "created": r[8]}

    def get(self, spool_id: int) -> dict | None:
        r = self.db.execute(f"select {_COLS} from spools where id=?", (spool_id,)).fetchone()
        return self._row(r) if r else None

    def list(self, include_archived: bool = False) -> list[dict]:
        where = "" if include_archived else "where archived=0"
        return [self._row(r) for r in self.db.execute(f"select {_COLS} from spools {where} order by id")]

    def create(self, name: str, material: str, colour: str, start_g: float,
               remaining_g: float | None = None, tray_id: int | None = None) -> dict:
        name, material, colour = _check(name, material, colour, start_g, remaining_g, tray_id)
        cur = self.db.execute(
            "insert into spools (name, material, colour, start_g, remaining_g, created) values (?,?,?,?,?,?)",
            (name, material, colour, float(start_g),
             float(start_g if remaining_g is None else remaining_g), now_iso()))
        if tray_id is not None:
            return self.assign(cur.lastrowid, tray_id)
        return self.get(cur.lastrowid)

    _EDITABLE = {"name", "material", "colour", "start_g", "remaining_g", "archived"}

    def update(self, spool_id: int, **fields) -> dict:
        if self.get(spool_id) is None:
            raise KeyError(spool_id)
        bad = set(fields) - self._EDITABLE
        if bad:
            raise ValueError(f"cannot change {', '.join(sorted(bad))}")
        if "colour" in fields:
            fields["colour"] = _norm(fields["colour"])
        if "archived" in fields:
            fields["archived"] = int(bool(fields["archived"]))
        for k in ("start_g", "remaining_g"):
            if k in fields and (not isinstance(fields[k], (int, float)) or fields[k] < 0):
                raise ValueError(f"{k} must be a number of grams")
        for k in ("name", "material"):
            if k in fields and not str(fields[k]).strip():
                raise ValueError(f"{k} cannot be empty")
        if fields:
            sets = ", ".join(f"{k}=?" for k in fields)
            self.db.execute(f"update spools set {sets} where id=?", (*fields.values(), spool_id))
            if fields.get("archived"):
                self.db.execute("update spools set tray_id=null where id=?", (spool_id,))
        return self.get(spool_id)

    def assign(self, spool_id: int, tray_id: int | None) -> dict:
        sp = self.get(spool_id)
        if sp is None:
            raise KeyError(spool_id)
        if tray_id is not None:
            if sp["archived"]:
                raise ValueError("an archived spool cannot go in a slot")
            self.db.execute("update spools set tray_id=null where tray_id=? and id<>?", (tray_id, spool_id))
        self.db.execute("update spools set tray_id=? where id=?", (tray_id, spool_id))
        return self.get(spool_id)

    def slot_status(self, canvas: list[Slot]) -> list[dict]:
        by_tray = {s["tray_id"]: s for s in self.list() if s["tray_id"] is not None}
        out = []
        for slot in canvas:
            sp = by_tray.get(slot.tray_id)
            out.append({"tray_id": slot.tray_id, "canvas_id": slot.canvas_id, "material": slot.material,
                        "colour": slot.color, "spool": sp, "mismatch": bool(sp and self._mismatch(sp, slot))})
        return out

    @staticmethod
    def _mismatch(sp: dict, slot: Slot) -> bool:
        if (sp["material"] or "").strip().lower() != (slot.material or "").strip().lower():
            return True
        try:
            return _distance(sp["colour"], slot.color) > COLOUR_MISMATCH
        except Exception:  # noqa: BLE001 - an empty or odd slot colour is not a mismatch
            return False

    async def deduct(self, print_id: int, grams: dict[int, float]) -> None:
        r = self.db.execute("select grams_json from prints where id=?", (print_id,)).fetchone()
        if r is None:
            raise KeyError(print_id)
        base = json.loads(r[0]) if r[0] else {}
        base.pop("suggested", None)
        base["by_tray"] = {str(t): round(float(g), 2) for t, g in grams.items()}
        low: list[Event] = []
        by_spool: dict[str, float] = {}
        for tray, g in grams.items():
            sr = self.db.execute("select id from spools where tray_id=? and archived=0", (int(tray),)).fetchone()
            if sr is not None:
                by_spool[str(sr[0])] = round(by_spool.get(str(sr[0]), 0.0) + float(g), 2)
        base["by_spool"] = by_spool  # which spool each gram came from, so a spool keeps its print history
        self.db.execute("update prints set grams_json=?, deduction='done' where id=?", (json.dumps(base), print_id))
        for tray, g in grams.items():
            r = self.db.execute("select id, name, remaining_g from spools where tray_id=? and archived=0",
                                (int(tray),)).fetchone()
            if r is None:
                continue
            before, after = r[2], max(0.0, r[2] - float(g))
            self.db.execute("update spools set remaining_g=? where id=?", (after, r[0]))
            if before >= LOW_G > after:
                low.append(Event("spool_low", "Spool low", f"{r[1]} in slot {int(tray) + 1}: {after:.0f} g left"))
        for e in low:
            try:
                await self.notify(e)
            except Exception:  # noqa: BLE001 - a push failure must not undo the deduction
                log.warning("spool_low notify failed", exc_info=True)

    async def on_print_finished(self, row: dict) -> None:
        r = self.db.execute("select deduction from prints where id=?", (row["id"],)).fetchone()
        if r is None or r[0] == "done":
            return
        sl = self.slice_of(row) if self.slice_of else None
        detail = None
        if sl is None and self.detail is not None:
            try:
                detail = await self.detail(row["filename"])
            except Exception:  # noqa: BLE001 - the printer may be gone; fall back to a manual split
                log.info("no file detail for %s", row["filename"], exc_info=True)
        certain, suggested = grams_by_tray(row, sl, detail)
        if certain is not None:
            await self.deduct(row["id"], certain)
            return
        base = dict(row.get("grams") or {})
        if suggested:
            base["suggested"] = {str(t): g for t, g in suggested.items()}
        self.db.execute("update prints set grams_json=?, deduction='needs_confirm' where id=?",
                        (json.dumps(base), row["id"]))

    def import_rows(self, rows: list[dict]) -> int:
        if self.db.execute("select 1 from spools limit 1").fetchone():
            raise SpoolsExist("spools already exist; import only works on an empty list")
        for r in rows:  # validate every row fully first so a bad one leaves nothing inserted
            try:
                _check(r.get("name"), r.get("material"), r.get("colour"), r.get("start_g"),
                       r.get("remaining_g"), r.get("tray_id"))
            except KeyError as e:
                raise ValueError(f"every row needs name, material, colour and start_g ({e})") from None
        trays = [r.get("tray_id") for r in rows if r.get("tray_id") is not None]
        if len(trays) != len(set(trays)):
            raise ValueError("two spools cannot share a tray_id")
        for r in rows:
            self.create(r["name"], r["material"], r["colour"], r["start_g"], r.get("remaining_g"), r.get("tray_id"))
        return len(rows)
