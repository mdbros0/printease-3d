import gzip
import struct
import time
from pathlib import Path

import numpy as np
import pytest

from printhub.library.toolpath import TYPES, write_toolpath

REAL = Path("data/library/e580374cd9d3/slices/6402a9b08477/plate_1.gcode")


def build(tmp_path, text):
    g = tmp_path / "a.gcode"
    g.write_text(text)
    out = tmp_path / "toolpath.bin.gz"
    info = write_toolpath(g, out)
    return info, parse(gzip.decompress(out.read_bytes()))


def parse(b):
    assert b[:4] == b"PHTP"
    ver, nt = struct.unpack_from("<HH", b, 4)
    assert ver == 1
    off = 8
    types = []
    for _ in range(nt):
        n = b[off]
        types.append(b[off + 1:off + 1 + n].decode())
        off += 1 + n
    nl, ns, ntr = struct.unpack_from("<III", b, off)
    off += 12
    off = (off + 3) & ~3
    lay = np.frombuffer(b, np.dtype([("z", "<f4"), ("h", "<f4"), ("s", "<u4"), ("t", "<u4")]), nl, off)
    off += 16 * nl

    def arr(dt, n):
        nonlocal off
        a = np.frombuffer(b, dt, n, off)
        off += a.nbytes
        return a
    d = {"types": types, "layers": lay}
    d["ss"] = arr("<f4", 3 * ns).reshape(-1, 3)
    d["se"] = arr("<f4", 3 * ns).reshape(-1, 3)
    d["ts"] = arr("<f4", 3 * ntr).reshape(-1, 3)
    d["te"] = arr("<f4", 3 * ntr).reshape(-1, 3)
    d["type"] = arr("u1", ns)
    d["tool"] = arr("u1", ns)
    d["speed"] = arr("<u2", ns)
    d["width"] = arr("u1", ns)
    assert off == len(b)
    return d


def test_layers_types_tools(tmp_path):
    info, d = build(tmp_path, """M83
;LAYER_CHANGE
;Z:0.2
;HEIGHT:0.2
;TYPE:Outer wall
G1 X1 Y1 F6000
G1 X10 Y0 E1
G1 X10 Y10 E1
;LAYER_CHANGE
;Z:0.4
;HEIGHT:0.2
T1
;TYPE:Sparse infill
G1 X0 Y10 E1
G1 X0 Y0 E1
""")
    assert {k: info[k] for k in ("layers", "segments", "travels")} == {"layers": 2, "segments": 4, "travels": 1}
    assert d["types"] == ["Outer wall", "Sparse infill"] and "Outer wall" in TYPES
    assert list(d["layers"]["s"]) == [0, 2] and list(d["layers"]["z"]) == pytest.approx([0.2, 0.4])
    assert list(d["layers"]["h"]) == pytest.approx([0.2, 0.2])
    assert list(d["tool"]) == [0, 0, 1, 1] and list(d["type"]) == [0, 0, 1, 1]
    assert list(d["layers"]["t"]) == [0, 1]
    assert d["se"][1].tolist() == pytest.approx([10, 10, 0.2])


def test_relative_e_and_retracts(tmp_path):
    info, d = build(tmp_path, """M83
;LAYER_CHANGE
;Z:0.2
;HEIGHT:0.2
G1 X0 Y0
G1 E-0.8
G0 X10
G1 E0.8
G1 X20 E1
""")
    assert info["travels"] == 1 and info["segments"] == 1


def test_absolute_e_and_g92(tmp_path):
    info, d = build(tmp_path, """M82
;LAYER_CHANGE
;Z:0.2
;HEIGHT:0.2
G1 X0 Y0
G1 X5 E1
G1 X10 E2
G92 E0
G1 X15 E0.5
G1 E0.1
G1 X20 E0.6
""")
    assert {k: info[k] for k in ("layers", "segments", "travels")} == {"layers": 1, "segments": 4 - 3, "travels": 0}  # all collinear, same style: merged


def test_absolute_g92_not_merged_when_turning(tmp_path):
    info, _ = build(tmp_path, "M82\n;LAYER_CHANGE\n;Z:0.2\nG1 X0 Y0\nG1 X5 E1\nG92 E0\nG1 X5 Y5 E1\n")
    assert info["segments"] == 2


def test_collinear_merge(tmp_path):
    lines = "".join(f"G1 X{i / 10:.1f} Y0 E.01\n" for i in range(1, 11))
    info, d = build(tmp_path, "M83\n;LAYER_CHANGE\n;Z:0.2\nG1 X0 Y0\n" + lines)
    assert info["segments"] == 1 and d["se"][0][0] == pytest.approx(1.0)
    info, _ = build(tmp_path, "M83\n;LAYER_CHANGE\n;Z:0.2\nG1 X0 Y0\nG1 X5 E1\nG1 X5 Y5 E1\n")
    assert info["segments"] == 2


def test_speed_and_width(tmp_path):
    info, d = build(tmp_path, "M83\n;LAYER_CHANGE\n;Z:0.2\nG1 X0 Y0\n;WIDTH:0.45\nG1 F6000\nG1 X5 E1\n")
    assert d["speed"][0] == 100 and d["width"][0] == 45


def test_arcs_are_straight_lines_and_no_layer_means_no_segments(tmp_path):
    info, d = build(tmp_path, "M83\nG1 X0 Y0\nG1 X1 E1\n;LAYER_CHANGE\n;Z:0.2\nG3 X5 Y5 I1 J1 E1\n")
    assert {k: info[k] for k in ("layers", "segments", "travels")} == {"layers": 1, "segments": 1, "travels": 0}


@pytest.mark.skipif(not REAL.is_file(), reason="real slice not available")
def test_real_slice_shrinks(tmp_path):
    out = tmp_path / "t.bin.gz"
    t = time.monotonic()
    info = write_toolpath(REAL, out)
    assert time.monotonic() - t < 20
    assert out.stat().st_size < 0.25 * REAL.stat().st_size
    assert info["layers"] > 800 and info["segments"] > 100000


def _fake_parsed():
    """Two layers; layer 1 = 3 outer-wall, 4 sparse-infill, 2 inner-wall segments, layer 2 = 2 outer-wall segments."""
    import numpy as np
    types = ["Outer wall", "Sparse infill", "Inner wall"]
    plan = [(0, 0.2), (0, 0.2), (0, 0.2), (1, 0.2), (1, 0.2), (1, 0.2), (1, 0.2), (2, 0.2), (2, 0.2), (0, 0.4), (0, 0.4)]
    n = len(plan)
    sx = [float(i) for i in range(n)]
    seg = (sx, [0.0] * n, [z for _, z in plan], [x + 1 for x in sx], [0.0] * n, [z for _, z in plan])
    attrs = ([t for t, _ in plan], [0] * n, [60] * n, [40] * n)
    layers = [[0.2, 0.2, 0, 0], [0.4, 0.2, 9, 0]]
    trav = ([0.0], [0.0], [0.2], [1.0], [1.0], [0.2])
    return types, layers, seg, attrs, trav


def test_reduce_leaves_a_small_slice_alone():
    from printhub.library.toolpath import reduce_for_preview
    *_, level = reduce_for_preview(_fake_parsed(), budget=100)
    assert level == 0


def test_reduce_drops_hidden_infill_first_and_keeps_layer_starts_right():
    from printhub.library.toolpath import reduce_for_preview
    types, layers, seg, attrs, trav, level = reduce_for_preview(_fake_parsed(), budget=7)
    assert level == 1                       # 11 segments - 4 sparse infill = 7, within budget
    assert len(seg[0]) == 7 and "Sparse infill" not in [types[t] for t in attrs[0]]
    assert [l[2] for l in layers] == [0, 5]  # layer 2 now starts after layer 1's 5 kept segments
    assert list(seg[2][5:]) == [0.4, 0.4]


def test_reduce_goes_to_inner_walls_then_merges_curves():
    from printhub.library.toolpath import reduce_for_preview
    types, layers, seg, attrs, trav, level = reduce_for_preview(_fake_parsed(), budget=4)
    names = {types[t] for t in attrs[0]}
    assert "Inner wall" not in names and "Sparse infill" not in names and "Outer wall" in names
    assert level == 3                       # 5 outer-wall segments left, over budget: the straight run merges
    assert len(seg[0]) <= 4
    assert layers[0][2] == 0 and layers[1][2] <= len(seg[0])
