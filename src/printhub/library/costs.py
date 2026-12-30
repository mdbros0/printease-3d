"""What prints cost: spool prices, an optional fallback price per kg and electricity, frozen per print; and stats.

A print's cost is written when it closes and again when its filament use is confirmed, so editing a price
later never rewrites past prints."""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta

DEFAULTS = {"currency": "$", "fallback_per_kg": None, "watts": None, "kwh_price": None}
RANGES = {"30d": timedelta(days=30), "12m": timedelta(days=365), "all": None}


def _num(v, name: str) -> float | None:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        raise ValueError(f"{name} must be a number that is not negative")
    return float(v)


def _hours(started: str, ended: str) -> float:
    try:
        s = (datetime.fromisoformat(ended) - datetime.fromisoformat(started)).total_seconds()
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, s / 3600)


class Costs:
    def __init__(self, db) -> None:
        self.db = db

    # ---- settings and prices

    def settings(self) -> dict:
        r = self.db.execute("select v from settings where k='cost'").fetchone()
        return {**DEFAULTS, **(json.loads(r[0]) if r else {})}

    def save_settings(self, d: dict) -> dict:
        bad = set(d) - set(DEFAULTS)
        if bad:
            raise ValueError(f"unknown settings: {', '.join(sorted(bad))}")
        out = self.settings()
        for k, v in d.items():
            if k == "currency":
                if not isinstance(v, str) or not 1 <= len(v.strip()) <= 5:
                    raise ValueError("the currency symbol must be 1 to 5 characters")
                out[k] = v.strip()
            else:
                out[k] = _num(v, k)
        self.db.execute("insert into settings (k, v) values ('cost', ?) on conflict(k) do update set v=excluded.v",
                        (json.dumps(out),))
        return out

    def prices(self) -> dict[int, float]:
        return {sid: p for sid, p in self.db.execute("select spool_id, price from spool_prices")}

    def price(self, spool_id: int) -> float | None:
        return self.prices().get(spool_id)

    def set_price(self, spool_id: int, price: float | None) -> None:
        price = _num(price, "price")
        if price is None:
            self.db.execute("delete from spool_prices where spool_id=?", (spool_id,))
        else:
            self.db.execute("insert into spool_prices (spool_id, price) values (?,?) "
                            "on conflict(spool_id) do update set price=excluded.price", (spool_id, price))

    def _per_gram(self) -> dict[int, float]:
        starts = dict(self.db.execute("select id, start_g from spools"))
        return {sid: p / starts[sid] for sid, p in self.prices().items() if starts.get(sid)}

    # ---- per print

    def _compute(self, started: str, ended: str, grams: dict, st: dict, per_g: dict[int, float]) -> dict | None:
        fallback = None if st["fallback_per_kg"] is None else st["fallback_per_kg"] / 1000
        by_spool = grams.get("by_spool")
        filament, estimate, known = 0.0, False, False
        if by_spool is not None:
            for sid, g in by_spool.items():
                p = per_g.get(int(sid))
                if p is not None:
                    filament += g * p
                    known = True
                elif fallback is not None:
                    filament += g * fallback
                    estimate = known = True
                else:
                    estimate = True
        elif fallback is not None:
            filament, estimate, known = float(grams.get("used_g") or 0) * fallback, True, True
        energy = 0.0
        if st["watts"] is not None and st["kwh_price"] is not None:
            energy, known = _hours(started, ended) * st["watts"] / 1000 * st["kwh_price"], True
        if not known:
            return None
        return {"filament": round(filament, 2), "energy": round(energy, 2), "total": round(filament + energy, 2),
                "estimate": estimate, "currency": st["currency"]}

    def record(self, print_id: int) -> dict | None:
        r = self.db.execute("select started, ended, grams_json from prints where id=?", (print_id,)).fetchone()
        if r is None or r[1] is None:
            return None
        cost = self._compute(r[0], r[1], json.loads(r[2]) if r[2] else {}, self.settings(), self._per_gram())
        if cost is None:
            self.db.execute("delete from print_costs where print_id=?", (print_id,))
            return None
        self.db.execute("insert into print_costs (print_id, filament, energy, estimate, currency) values (?,?,?,?,?) "
                        "on conflict(print_id) do update set filament=excluded.filament, energy=excluded.energy, "
                        "estimate=excluded.estimate, currency=excluded.currency",
                        (print_id, cost["filament"], cost["energy"], int(cost["estimate"]), cost["currency"]))
        return cost

    def backfill(self) -> dict:
        """Price finished prints that have no cost yet, at today's prices, always as estimates. Prints that already
        have a cost keep it. Returns how many were priced and how many still can't be (no price for their spools)."""
        rows = self.db.execute("select p.id from prints p left join print_costs c on c.print_id = p.id "
                               "where p.ended is not null and c.print_id is null").fetchall()
        priced = 0
        for (pid,) in rows:
            if self.record(pid) is not None:
                self.db.execute("update print_costs set estimate=1 where print_id=?", (pid,))
                priced += 1
        return {"priced": priced, "unpriced": len(rows) - priced}

    async def on_print_finished(self, row: dict) -> None:
        self.record(row["id"])

    def cost_of(self, print_id: int) -> dict | None:
        r = self.db.execute("select filament, energy, estimate, currency from print_costs where print_id=?",
                            (print_id,)).fetchone()
        if r is None:
            return None
        return {"filament": r[0], "energy": r[1], "total": round(r[0] + r[1], 2), "estimate": bool(r[2]), "currency": r[3]}

    # ---- stats

    @staticmethod
    def since(range_: str) -> str:
        span = RANGES[range_]
        return (datetime.now() - span).isoformat(timespec="seconds") if span else ""

    def stats(self, range_: str) -> dict:
        if range_ not in RANGES:
            raise ValueError("range must be 30d, 12m or all")
        since = self.since(range_)
        rows = self.db.execute(
            "select p.id, p.slice_id, p.printer_filename, p.started, p.ended, p.result, p.grams_json, "
            "c.filament, c.energy, o.outcome from prints p left join print_costs c on c.print_id = p.id "
            "left join print_outcomes o on o.print_id = p.id where p.ended is not null and p.ended >= ?", (since,)).fetchall()
        spools = {sid: (m, col) for sid, m, col in self.db.execute("select id, material, colour from spools")}
        per_g = self._per_gram()
        out = {"range": range_, "prints": len(rows), "completed": 0, "cancelled": 0, "hours": 0.0, "grams": 0.0,
               "cost": None, "currency": self.settings()["currency"], "rated": 0, "good": 0}
        by_fil: dict[tuple[str, str], dict] = {}
        top: dict[tuple[str | None, str], int] = {}
        for pid, slice_id, fn, started, ended, result, gj, fil, en, outcome in rows:
            out["completed"] += result == "completed"
            out["cancelled"] += result == "cancelled"
            out["hours"] += _hours(started, ended)
            grams = json.loads(gj) if gj else {}
            out["grams"] += float(grams.get("used_g") or 0)
            if fil is not None:
                out["cost"] = (out["cost"] or 0.0) + fil + en
            if outcome:
                out["rated"] += 1
                out["good"] += outcome == "good"
            for sid, g in (grams.get("by_spool") or {}).items():
                m, col = spools.get(int(sid), ("Unknown", ""))
                f = by_fil.setdefault((m, col), {"material": m, "colour": col, "grams": 0.0, "cost": None})
                f["grams"] += g
                if int(sid) in per_g:
                    f["cost"] = (f["cost"] or 0.0) + g * per_g[int(sid)]
            if result == "completed":
                top[(slice_id, fn)] = top.get((slice_id, fn), 0) + 1
        out["hours"] = round(out["hours"], 1)
        out["grams"] = round(out["grams"], 1)
        if out["cost"] is not None:
            out["cost"] = round(out["cost"], 2)
        for f in by_fil.values():
            f["grams"] = round(f["grams"], 1)
            f["cost"] = None if f["cost"] is None else round(f["cost"], 2)
        out["by_filament"] = sorted(by_fil.values(), key=lambda f: -f["grams"])
        out["top"] = [{"slice_id": s, "filename": fn, "prints": n}
                      for (s, fn), n in top.items()]   # every one: the caller adds up slices of one model
        return out
