"""Real slices: the prime tower really prints, and a file without a plate entry stays where its parts are."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from printhub.library.slicing import SliceRequest, plan_tools
from printhub.library.threemf import read_3mf
from printhub.library.worker import run_slice
from parted import boxes_3mf, measure
from test_part_real import HAVE, PROCESS, cube, pytestmark  # noqa: F401 - the mark skips this file without OrcaSlicer

TWO = ("#FF0000", "#0000FF")


def go(src, out, slots, **body):
    info = read_3mf(src)
    req = SliceRequest.from_json({"plate": 1, "process": PROCESS, "slots": slots, **body})
    r = run_slice(src, info, req, plan_tools(info, info.plates[0], req.slots, []), out)
    return r, (out / "x").parent.joinpath(r["gcode"]).read_text(encoding="utf-8", errors="replace")


def test_a_two_colour_plate_gets_its_prime_tower_unless_it_cannot(tmp_path):
    def file(name, *things):
        return boxes_3mf(tmp_path / name, [list(things)], filaments=TWO)
    b = {"extruder": 2}
    same = file("a.3mf", cube("One", {}, 40), cube("Two", b, 90))
    mixed = file("b.3mf", cube("One", {}, 40), cube("Two", {**b, "layer_height": "0.12"}, 90))
    slots = {"1": 0, "2": 1}
    with ThreadPoolExecutor(4) as ex:
        on = ex.submit(go, same, tmp_path / "on", slots)
        off = ex.submit(go, same, tmp_path / "off", slots, overrides={"enable_prime_tower": False})
        mix = ex.submit(go, mixed, tmp_path / "mix", slots, overrides={"enable_prime_tower": True})
        one = ex.submit(go, same, tmp_path / "one", {"1": 0, "2": 0}, overrides={"enable_prime_tower": True})
        on, off, mix, one = on.result(), off.result(), mix.result(), one.result()
    assert ";TYPE:Prime tower" in on[1] and on[0]["prime_tower"] == "on"
    assert on[0]["prime_tower_g"] == pytest.approx(float(on[0]["filament_g"]) - float(off[0]["filament_g"]), abs=0.15) and on[0]["prime_tower_g"] > 0
    assert "prime_tower_g" not in off[0]
    assert ";TYPE:Prime tower" not in off[1] and off[0]["prime_tower"] == "off"
    assert ";TYPE:Prime tower" not in mix[1] and mix[0]["prime_tower"] == "layer_heights"   # OrcaSlicer refuses one there: slice without, and say so
    assert 0.12 in measure(mix[0]["gcode"])["Two"]["heights"]
    assert one[0]["prime_tower"] == "off"   # one colour never needs one, and asking for it is no error


@pytest.mark.parametrize("kw", [{"config": False}, {"plate_entries": False}])
def test_a_file_without_a_plate_entry_slices_where_its_parts_are(tmp_path, kw):
    src = boxes_3mf(tmp_path / "s.3mf", [[cube("Left", {}, 5, 30), cube("Right", {}, 225, 200)]], **kw)
    from printhub.library.parts import plate_parts
    want = {p.name: p.bbox for p in plate_parts(src, read_3mf(src), 1)[0]}
    r, _ = go(src, tmp_path / "out", {"1": 0}, overrides={"brim_type": "no_brim"})
    assert not r["layout_changed"]
    for name, p in measure(r["gcode"]).items():
        assert p["box"] == pytest.approx([want[name][i] for i in (0, 1, 3, 4)], abs=1)


def test_a_part_drawn_off_the_plate_is_arranged_at_once(tmp_path, monkeypatch):
    """Such a file was never laid out: a first try where the part is can only fail."""
    from printhub.library import worker
    tries = []
    real = worker._run_orca
    monkeypatch.setattr(worker, "_run_orca", lambda *a, **k: tries.append(a[6]) or real(*a, **k))
    src = boxes_3mf(tmp_path / "s.3mf", [[cube("Origin", {}, -10, -10)]], config=False)
    r, _ = go(src, tmp_path / "out", {"1": 0})
    assert r["layout_changed"] and tries == [True]
