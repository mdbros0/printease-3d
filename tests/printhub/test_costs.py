import json
from datetime import datetime, timedelta

import pytest

from printhub.db import open_db
from printhub.library.costs import Costs


@pytest.fixture
def db(tmp_path):
    return open_db(tmp_path / "t.db")


def spool(db, sid, start_g=1000.0, material="PLA", colour="#000000"):
    db.execute("insert into spools (id, name, material, colour, start_g, remaining_g, created) values (?,?,?,?,?,?,?)",
               (sid, f"S{sid}", material, colour, start_g, start_g, "2026-01-01"))


def a_print(db, pid, grams, result="completed", hours=2.0, ended=None, slice_id=None, filename="x.gcode"):
    end = ended or datetime.now()
    start = end - timedelta(hours=hours)
    db.execute("insert into prints (id, slice_id, printer_filename, started, ended, result, grams_json) values (?,?,?,?,?,?,?)",
               (pid, slice_id, filename, start.isoformat(timespec="seconds"),
                None if result == "printing" else end.isoformat(timespec="seconds"), result, json.dumps(grams)))


def test_priced_spools_give_an_exact_cost(db):
    c = Costs(db)
    spool(db, 1, start_g=1000)
    c.set_price(1, 20.0)                      # 2 cents a gram
    a_print(db, 1, {"used_g": 50, "by_spool": {"1": 50}})
    assert c.record(1) == {"filament": 1.0, "energy": 0.0, "total": 1.0, "estimate": False, "currency": "$"}
    assert c.cost_of(1)["total"] == 1.0


def test_unpriced_grams_use_the_fallback_and_are_an_estimate(db):
    c = Costs(db)
    spool(db, 1)
    c.set_price(1, 20.0)
    c.save_settings({"fallback_per_kg": 30.0})
    a_print(db, 1, {"used_g": 100, "by_spool": {"1": 40, "2": 60}})   # spool 2 has no price
    assert c.record(1) == {"filament": 2.6, "energy": 0.0, "total": 2.6, "estimate": True, "currency": "$"}
    a_print(db, 2, {"used_g": 10})                                     # never deducted per spool
    assert c.record(2)["filament"] == 0.3 and c.record(2)["estimate"] is True


def test_no_price_and_no_fallback_means_no_cost(db):
    c = Costs(db)
    a_print(db, 1, {"used_g": 10})
    assert c.record(1) is None and c.cost_of(1) is None


def test_energy_is_added_when_watts_and_price_are_set(db):
    c = Costs(db)
    c.save_settings({"fallback_per_kg": 20.0, "watts": 150, "kwh_price": 0.4, "currency": "€"})
    a_print(db, 1, {"used_g": 0}, hours=2.0)
    assert c.record(1) == {"filament": 0.0, "energy": 0.12, "total": 0.12, "estimate": True, "currency": "€"}


def test_cost_is_frozen_until_recorded_again(db):
    c = Costs(db)
    spool(db, 1)
    c.set_price(1, 20.0)
    a_print(db, 1, {"used_g": 50, "by_spool": {"1": 50}})
    c.record(1)
    c.set_price(1, 40.0)
    assert c.cost_of(1)["total"] == 1.0
    c.record(1)                              # e.g. after a confirmed deduction
    assert c.cost_of(1)["total"] == 2.0


@pytest.mark.parametrize("bad", [{"fallback_per_kg": -1}, {"watts": "x"}, {"currency": ""}, {"currency": "x" * 6}, {"nope": 1}])
def test_bad_settings_are_refused(db, bad):
    with pytest.raises(ValueError):
        Costs(db).save_settings(bad)


def test_negative_price_is_refused(db):
    spool(db, 1)
    with pytest.raises(ValueError):
        Costs(db).set_price(1, -5)


def test_stats_over_a_range(db):
    c = Costs(db)
    spool(db, 1, material="PLA", colour="#000000")
    c.set_price(1, 20.0)
    a_print(db, 1, {"used_g": 50, "by_spool": {"1": 50}}, hours=2)
    a_print(db, 2, {"used_g": 10, "by_spool": {"1": 10}}, result="cancelled", hours=1)
    a_print(db, 3, {"used_g": 99}, hours=5, ended=datetime.now() - timedelta(days=60))   # outside 30 days
    a_print(db, 4, {"used_g": 5}, result="printing")                                       # open: never counted
    for pid in (1, 2, 3):
        c.record(pid)
    db.execute("insert into print_outcomes (print_id, outcome, updated) values (1, 'good', 'x'), (2, 'problem', 'x')")
    s = c.stats("30d")
    assert (s["prints"], s["completed"], s["cancelled"]) == (2, 1, 1)
    assert s["hours"] == 3.0 and s["grams"] == 60.0 and s["cost"] == 1.2
    assert (s["rated"], s["good"]) == (2, 1)
    assert s["by_filament"] == [{"material": "PLA", "colour": "#000000", "grams": 60.0, "cost": 1.2}]
    assert c.stats("all")["prints"] == 3
    assert Costs(db).stats("all")["currency"] == "$"


def test_price_past_prints_fills_only_unpriced_finished_prints_as_estimates(db):
    c = Costs(db)
    spool(db, 1, start_g=1000)
    a_print(db, 1, {"used_g": 50, "by_spool": {"1": 50}})        # finished before any price existed
    a_print(db, 2, {"used_g": 10, "by_spool": {"1": 10}})
    a_print(db, 3, {"used_g": 5}, result="printing")              # still running: left alone
    c.set_price(1, 20.0)
    c.record(2)                                                   # already priced: kept as it is
    db.execute("update print_costs set filament=9.99 where print_id=2")
    assert c.backfill() == {"priced": 1, "unpriced": 0}
    assert c.cost_of(1) == {"filament": 1.0, "energy": 0.0, "total": 1.0, "estimate": True, "currency": "$"}
    assert c.cost_of(2)["filament"] == 9.99 and c.cost_of(3) is None
    assert c.backfill() == {"priced": 0, "unpriced": 0}           # running it again changes nothing


def test_price_past_prints_counts_what_it_cannot_price(db):
    c = Costs(db)
    a_print(db, 1, {"used_g": 50, "by_spool": {"7": 50}})        # spool without a price, no fallback
    assert c.backfill() == {"priced": 0, "unpriced": 1}
