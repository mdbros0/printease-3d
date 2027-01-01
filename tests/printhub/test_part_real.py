"""Real slices: settings of single parts, measured per part in the G-code OrcaSlicer writes."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from orcaslicer_mcp import orca
from printhub.library import edits
from printhub.library.combine import build_combined
from printhub.library.slicing import SliceRequest, plan_tools
from printhub.library.threemf import read_3mf
from printhub.library.worker import run_slice
from parted import Thing, Vol, boxes_3mf, measure

PROCESS = "0.20 Balanced – PrintEase"
try:
    orca.find_exe()
    HAVE = (orca.profiles_root(orca.find_exe()) / "Elegoo" / "process" / "PrintEase").is_dir()
except orca.OrcaError:
    HAVE = False
pytestmark = pytest.mark.skipif(not HAVE, reason="OrcaSlicer or its profiles are not here")

FINE = {"layer_height": "0.12", "wall_loops": "5", "sparse_infill_density": "40%", "brim_type": "outer_only", "brim_width": "4"}
BARE = {"brim_type": "no_brim"}
TREES = {"supports": True, "support_style": "trees"}


def at(x, y): return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, 0, 1]


def cube(name, settings, x, y=100, *more, **kw):
    return Thing(name, [Vol([(0, 0, 0, 20)], **kw), *more], settings, (x, y))


def table(name, settings, x, y=100):
    """A 24 mm block on a 10 mm leg: it needs supports."""
    return Thing(name, [Vol([(7, 7, 0, 10), (0, 0, 10, 24)])], settings, (x, y))


def cut(src, out, added=None, want_parts=False, **body):
    info = read_3mf(src)
    req = SliceRequest.from_json({"plate": 1, "process": PROCESS, "slots": {"1": 0}, **body})
    req.added = added or {}
    r = run_slice(src, info, req, plan_tools(info, info.plates[0], req.slots, []), out)
    return {**measure(r["gcode"]), "parts": r["parts"]} if want_parts else measure(r["gcode"])


def test_every_part_prints_its_own_way_with_tree_supports_on(tmp_path):
    src = boxes_3mf(tmp_path / "s.3mf", [[cube("Fine", FINE, 20), cube("Plain", BARE, 60), table("Table", BARE, 100), table("Bald", {**BARE, "enable_support": "0"}, 140),
                                          cube("Mod", BARE, 60, 140, Vol([(4, 4, 4, 12)], {"sparse_infill_density": "80%"}, "modifier_part"))]])
    with ThreadPoolExecutor(4) as ex:
        on = ex.submit(cut, src, tmp_path / "on", overrides=TREES)
        off = ex.submit(cut, src, tmp_path / "off", overrides=TREES, use_part_settings=False)
        edited = ex.submit(cut, src, tmp_path / "edit", want_parts=True, overrides=TREES, part_settings={"20": {"wall_loops": 6, "layer_height": 0.16}, "10": {"wall_loops": None}})
        none = ex.submit(cut, src, tmp_path / "none", overrides={"supports": False})
        on, off, edited, none = on.result(), off.result(), edited.result(), none.result()
    assert 0.12 in on["Fine"]["heights"] and 0.12 not in on["Plain"]["heights"]
    assert on["Fine"]["walls"] > on["Plain"]["walls"] + 1 and on["Fine"]["infill"] > 1.5 * on["Plain"]["infill"]
    assert on["Fine"]["brim"] and not on["Plain"]["brim"]
    assert on["Table"]["support"] and not on["Bald"]["support"]
    assert on["Mod"]["infill"] > 1.5 * on["Plain"]["infill"]          # the denser area inside it
    assert off["Fine"]["heights"] == off["Plain"]["heights"] and off["Fine"]["walls"] == off["Plain"]["walls"] and off["Bald"]["support"]
    assert edited["Plain"]["walls"] > on["Plain"]["walls"] + 1 and 0.16 in edited["Plain"]["heights"]
    assert edited["Fine"]["walls"] == on["Plain"]["walls"] and 0.12 in edited["Fine"]["heights"]
    assert not any(p["support"] for p in none.values())
    told = {p["name"]: p["values"] for p in edited["parts"]}
    assert told["Plain"]["wall_loops"] == 6 and told["Plain"]["layer_height"] == 0.16 and "wall_loops" not in told["Fine"] and told["Bald"]["supports"] is False


def test_copies_and_an_added_model_keep_theirs(tmp_path):
    host = boxes_3mf(tmp_path / "h.3mf", [[cube("Host", {}, 20)]])
    guest = boxes_3mf(tmp_path / "g.3mf", [[cube("Guest", FINE, 20)]])
    mid = "0123456789ab"
    got = cut(host, tmp_path / "out", {mid: edits.AddedModel(guest, read_3mf(guest), "Guest")}, overrides={"brim_type": "no_brim"},
              part_settings={"10": {"wall_loops": 6}},
              parts=[{"id": "10#0", "include": True, "transform": at(20, 60)}, {"id": "10#1", "include": True, "transform": at(60, 60)},
                     {"id": f"+{mid}#0", "include": True, "transform": at(120, 120)}])
    assert len(got) == 3
    guest_, hosts = got.pop("Guest"), list(got.values())
    assert 0.12 in guest_["heights"] and guest_["brim"] and guest_["infill"] > 1.5 * hosts[0]["infill"]
    assert [h["walls"] for h in hosts] == [hosts[0]["walls"]] * 2 and hosts[0]["walls"] > 4 and not any(0.12 in h["heights"] for h in hosts)


def test_a_combined_model_prints_each_part_its_own_way(tmp_path):
    """Through OrcaSlicer's own arrange, which rewrites the file."""
    one = boxes_3mf(tmp_path / "one.3mf", [[cube("A", FINE, 20, attrs=' paint_seam="4"')], [cube("B", BARE, 20)]])
    two = boxes_3mf(tmp_path / "two.3mf", [[cube("C", FINE, 20), cube("D", BARE, 60, 100, Vol([(4, 4, 4, 12)], {"sparse_infill_density": "80%"}, "modifier_part"))]])
    items = [({"id": m, "name": m}, f, read_3mf(f), n) for m, f, n in (("one", one, 1), ("one", one, 2), ("two", two, 1))]
    out = build_combined(items, PROCESS, tmp_path / "work")
    import zipfile
    z = zipfile.ZipFile(out)
    assert sum(z.read(n).count(b'paint_seam="4"') for n in z.namelist() if n.endswith(".model")) == 12
    got = cut(out, tmp_path / "out", overrides=TREES)
    a, b, c, d = (next(v for k, v in got.items() if k.split(".")[0].endswith(n)) for n in "ABCD")
    for fine in (a, c):
        assert 0.12 in fine["heights"] and fine["brim"] and fine["walls"] > b["walls"] + 1
    for bare in (b, d):
        assert 0.12 not in bare["heights"] and bare["brim"] < min(a["brim"], c["brim"]) / 3   # (the arranged brims reach the neighbours)
    assert d["infill"] > 1.5 * b["infill"]


def test_a_plain_file_can_be_edited_too(tmp_path):
    plain = boxes_3mf(tmp_path / "p.3mf", [[cube("Host", {}, 118, 118)]], config=False)
    with ThreadPoolExecutor(2) as ex:
        a, b = ex.submit(cut, plain, tmp_path / "a"), ex.submit(cut, plain, tmp_path / "b", part_settings={"10": {"wall_loops": 6}})
        assert next(iter(b.result().values()))["walls"] > next(iter(a.result().values()))["walls"] + 1
