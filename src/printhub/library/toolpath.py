"""G-code -> compact binary toolpath ("PHTP" v1) for the phone preview.

Layout (little-endian, the whole file gzipped):
  magic "PHTP" | u16 version=1 | u16 ntypes | ntypes x (u8 len, utf-8 name)
  u32 nlayers | u32 nseg | u32 ntravel | pad to 4
  nlayers x (f32 z, f32 height, u32 firstSeg, u32 firstTravel)
  f32[3*nseg] segStart | f32[3*nseg] segEnd | f32[3*ntravel] travStart | f32[3*ntravel] travEnd
  u8[nseg] type | u8[nseg] tool | u16[nseg] speed (mm/s) | u8[nseg] width (0.01 mm, 0 = unknown)
"""
from __future__ import annotations

import gzip
import math
import os
import struct
import uuid
from pathlib import Path

import numpy as np

MAGIC = b"PHTP"
VERSION = 1
TYPES: list[str] = ["Inner wall", "Outer wall", "Overhang wall", "Sparse infill", "Internal solid infill",
                    "Top surface", "Bottom surface", "Bridge", "Gap infill", "Skirt", "Brim", "Support",
                    "Support interface", "Prime tower", "Custom"]  # names Orca emits; a file's own table wins

_COS_MERGE = math.cos(math.radians(2.0))
_GRID = 16
_LAYER_DTYPE = np.dtype([("z", "<f4"), ("h", "<f4"), ("s", "<u4"), ("t", "<u4")])


def _parse(gcode: Path):
    types: list[str] = []
    type_idx: dict[str, int] = {}
    cur_type = -1
    tool = 0
    width = 0
    speed = 0
    x = y = z = e = 0.0
    rel_pos = False
    rel_e = False
    layers: list[tuple] = []  # z, height, firstSeg, firstTravel
    pending_layer = False
    prev_z = 0.0
    S: list[list[float]] = [[], [], [], [], [], []]  # sx sy sz ex ey ez
    sx, sy, sz, ex_, ey_, ez_ = S
    st: list[int] = []
    sk: list[int] = []
    sp: list[int] = []
    sw: list[int] = []
    T: list[list[float]] = [[], [], [], [], [], []]
    tsx, tsy, tsz, tex, tey, tez = T
    layer_seg0 = 0

    with open(gcode, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line or line[0] == "\n" or line[0] == "\r":
                continue
            c0 = line[0]
            if c0 == ";":
                if line.startswith(";TYPE:"):
                    name = line[6:].strip()
                    cur_type = type_idx.get(name, -1)
                    if cur_type < 0:
                        cur_type = type_idx[name] = len(types)
                        types.append(name)
                elif line.startswith(";WIDTH:"):
                    try:
                        width = min(255, max(0, round(float(line[7:]) * 100)))
                    except ValueError:
                        pass
                elif line.startswith(";LAYER_CHANGE"):
                    pending_layer = True
                elif pending_layer and line.startswith(";Z:"):
                    try:
                        nz = float(line[3:])
                    except ValueError:
                        continue
                    pending_layer = False
                    layers.append([nz, nz - prev_z, len(sx), len(tsx)])
                    layer_seg0 = len(sx)
                    prev_z = nz
                    if z == 0.0:  # no Z move yet: the layer's own Z is the best guess
                        z = nz
                elif line.startswith(";HEIGHT:") and layers:
                    try:
                        layers[-1][1] = float(line[8:])
                    except ValueError:
                        pass
                continue
            if c0 == "T" and line[1:2].isdigit():
                try:
                    tool = max(0, min(255, int(line[1:].split(";")[0])))
                except ValueError:
                    pass
                continue
            if c0 != "G" and c0 != "M":
                continue
            i = line.find(";")
            if i >= 0:
                line = line[:i]
            parts = line.split()
            if not parts:
                continue
            cmd = parts[0]
            if cmd == "G1" or cmd == "G0" or cmd == "G2" or cmd == "G3":
                nx, ny, nz_, ne = x, y, z, None
                for tok in parts[1:]:
                    c = tok[0]
                    try:
                        if c == "X":
                            nx = x + float(tok[1:]) if rel_pos else float(tok[1:])
                        elif c == "Y":
                            ny = y + float(tok[1:]) if rel_pos else float(tok[1:])
                        elif c == "Z":
                            nz_ = z + float(tok[1:]) if rel_pos else float(tok[1:])
                        elif c == "E":
                            ne = float(tok[1:])
                        elif c == "F":
                            speed = round(float(tok[1:]) / 60)
                    except ValueError:
                        pass
                extruding = False
                if ne is not None:
                    if rel_e:
                        extruding = ne > 0
                        # relative: e itself is not tracked
                    else:
                        extruding = ne > e
                        e = ne
                if (nx != x or ny != y) and layers:
                    if extruding:
                        merged = False
                        n = len(sx)
                        if (n > layer_seg0 and st[-1] == cur_type and sk[-1] == tool and sp[-1] == speed
                                and sw[-1] == width and ex_[-1] == x and ey_[-1] == y and ez_[-1] == z
                                and nz_ == z):
                            ax = ex_[-1] - sx[-1]
                            ay = ey_[-1] - sy[-1]
                            bx = nx - x
                            by = ny - y
                            la = math.hypot(ax, ay)
                            lb = math.hypot(bx, by)
                            if la > 0 and lb > 0 and (ax * bx + ay * by) >= _COS_MERGE * la * lb:
                                ex_[-1] = nx
                                ey_[-1] = ny
                                merged = True
                        if not merged:
                            if cur_type < 0:
                                cur_type = type_idx.setdefault("Custom", len(types))
                                if cur_type == len(types):
                                    types.append("Custom")
                            sx.append(x); sy.append(y); sz.append(z)
                            ex_.append(nx); ey_.append(ny); ez_.append(nz_)
                            st.append(cur_type); sk.append(tool); sp.append(min(speed, 65535)); sw.append(width)
                    else:
                        tsx.append(x); tsy.append(y); tsz.append(z)
                        tex.append(nx); tey.append(ny); tez.append(nz_)
                x, y, z = nx, ny, nz_
            elif cmd == "G90":
                rel_pos = False
            elif cmd == "G91":
                rel_pos = True
            elif cmd == "M82":
                rel_e = False
            elif cmd == "M83":
                rel_e = True
            elif cmd == "G92":
                for tok in parts[1:]:
                    c = tok[0]
                    try:
                        v = float(tok[1:]) if len(tok) > 1 else 0.0
                    except ValueError:
                        continue
                    if c == "E":
                        e = v
                    elif c == "X":
                        x = v
                    elif c == "Y":
                        y = v
                    elif c == "Z":
                        z = v
                if len(parts) == 1:
                    e = 0.0
    return types, layers, (sx, sy, sz, ex_, ey_, ez_), (st, sk, sp, sw), (tsx, tsy, tsz, tex, tey, tez)


def parse(gcode: Path):
    """The parsed toolpath `(types, layers, segments, attrs, travels)`; pass it to `write_toolpath(parsed=)`
    and to the slice checks so a G-code is only parsed once."""
    return _parse(Path(gcode))


# Preview budget. A phone draws every segment on every frame, so a very large slice is thinned for display
# only (the G-code and the slice checks keep the full detail). SlicePilot does the same: hidden infill goes first.
SEGMENT_BUDGET = 200_000
TRAVEL_BUDGET = 100_000
# types that lie inside the part, in the order they are dropped
_LEVEL1 = ("Sparse infill", "Gap infill")
_LEVEL2 = ("Internal solid infill", "Inner wall")
_COS_COALESCE = math.cos(math.radians(14.0))
_COALESCE_MAX_MM = 4.0


def _coalesce(keep_idx: np.ndarray, seg, attrs):
    """Merge runs of touching, same-attribute segments that bend by less than ~14 degrees (long curves) into
    one segment, each run at most 4 mm. Works on the kept indices; returns (index of the run's first segment,
    its new end x, y, z) per merged run."""
    sx, sy, ex, ey, ez = (np.asarray(seg[i], "f8") for i in (0, 1, 3, 4, 5))
    sz = np.asarray(seg[2], "f8")
    st, sk, sp, sw = (np.asarray(a) for a in attrs)
    out_i, out_x, out_y, out_z = [], [], [], []
    run = -1
    rx = ry = 0.0
    run_len = 0.0
    run_dx = run_dy = 0.0
    last = -1
    for i in keep_idx.tolist():
        ax, ay = ex[i] - sx[i], ey[i] - sy[i]
        la = math.hypot(ax, ay)
        if (run >= 0 and la > 0 and run_len + la <= _COALESCE_MAX_MM and sx[i] == rx and sy[i] == ry
                and sz[i] == ez[last] and ez[i] == sz[i]
                and st[i] == st[last] and sk[i] == sk[last] and sp[i] == sp[last] and sw[i] == sw[last]
                and (ax * run_dx + ay * run_dy) >= _COS_COALESCE * la * math.hypot(run_dx, run_dy)):
            out_x[-1], out_y[-1] = ex[i], ey[i]
            run_len += la
            run_dx, run_dy = ax, ay
        else:
            out_i.append(i); out_x.append(ex[i]); out_y.append(ey[i]); out_z.append(ez[i])
            run = len(out_i) - 1
            run_len, run_dx, run_dy = la, ax, ay
        rx, ry = ex[i], ey[i]
        last = i
    return np.asarray(out_i, dtype=np.int64), out_x, out_y, out_z


def reduce_for_preview(parsed, budget: int = SEGMENT_BUDGET, travel_budget: int = TRAVEL_BUDGET):
    """`parsed` thinned to about `budget` segments: (types, layers, seg, attrs, trav, level). Level 0 = unchanged.
    Level 1 drops sparse infill, 2 also internal solid infill and inner walls, 3 also merges gently curving runs.
    Outer walls, top/bottom surfaces, overhangs, bridges, supports, brims and the prime tower always stay."""
    types, layers, seg, attrs, trav = parsed
    ns, ntr = len(seg[0]), len(trav[0])
    if ns <= budget and ntr <= travel_budget:
        return types, layers, seg, attrs, trav, 0
    st = np.asarray(attrs[0])
    name = {n: i for i, n in enumerate(types)}
    keep = np.ones(ns, dtype=bool)
    level = 0
    for lv, group in ((1, _LEVEL1), (2, _LEVEL2)):
        if keep.sum() <= budget:
            break
        for g in group:
            if g in name:
                keep &= st != name[g]
        level = lv
    idx = np.flatnonzero(keep)
    cols = [np.asarray(c, "f8")[idx] for c in seg]
    at = [np.asarray(a)[idx] for a in attrs]
    if len(idx) > budget:
        level = 3
        first, nx, ny, nz = _coalesce(idx, seg, attrs)
        cols = [np.asarray(seg[0], "f8")[first], np.asarray(seg[1], "f8")[first], np.asarray(seg[2], "f8")[first],
                np.asarray(nx), np.asarray(ny), np.asarray(nz)]
        at = [np.asarray(a)[first] for a in attrs]
        idx = first
    if ns:
        before = np.concatenate([[0], np.cumsum(keep)])      # kept segments before each original index
        # new layer starts: how many kept (and merged) segments come before the layer's first original segment
        pos = np.searchsorted(idx, [l[2] for l in layers], side="left") if len(idx) else np.zeros(len(layers), int)
    else:
        pos = np.zeros(len(layers), int)
    tcols, tfirst = trav, [l[3] for l in layers]
    if ntr > travel_budget:
        step = -(-ntr // travel_budget)
        sel = np.arange(0, ntr, step)
        tcols = tuple(np.asarray(c, "f8")[sel] for c in trav)
        tfirst = np.searchsorted(sel, tfirst, side="left")
        level = max(level, 1)
    new_layers = [[l[0], l[1], int(pos[i]), int(tfirst[i])] for i, l in enumerate(layers)]
    return types, new_layers, tuple(cols), tuple(at), tuple(tcols), level


def write_toolpath(gcode: Path, dest: Path, parsed=None) -> dict:
    """Parse `gcode` (unless `parsed` is given) and write the gzipped v1 toolpath file to `dest`.
    A very large slice is thinned for the preview (see `reduce_for_preview`); the result says by how much."""
    full = parsed if parsed is not None else _parse(Path(gcode))
    types, layers, seg, attrs, trav, level = reduce_for_preview(full)
    ns, ntr = len(seg[0]), len(trav[0])
    head = bytearray(MAGIC + struct.pack("<HH", VERSION, len(types)))
    for t in types:
        b = t.encode("utf-8")[:255]
        head += bytes([len(b)]) + b
    head += struct.pack("<III", len(layers), ns, ntr)
    head += b"\0" * (-len(head) % 4)
    lay = np.zeros(len(layers), _LAYER_DTYPE)
    for i, (z, h, s, t) in enumerate(layers):
        lay[i] = (z, h, s, t)

    def pts(cols) -> bytes:
        if len(cols[0]) == 0:
            return b""
        # X/Y snap to 1/16 mm: invisible next to a 0.4 mm line, and it makes the floats gzip ~35 % smaller
        xy = [(np.round(np.asarray(c, "f8") * _GRID) / _GRID).astype("<f4") for c in cols[:2]]
        return np.column_stack([*xy, np.asarray(cols[2], "<f4")]).tobytes()
    dest = Path(dest)
    tmp = dest.with_name(f"{dest.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    with gzip.GzipFile(tmp, "wb", compresslevel=6, mtime=0) as out:
        out.write(bytes(head))
        out.write(lay.tobytes())
        out.write(pts(seg[:3])); out.write(pts(seg[3:]))
        out.write(pts(trav[:3])); out.write(pts(trav[3:]))
        out.write(np.asarray(attrs[0], "u1").tobytes())
        out.write(np.asarray(attrs[1], "u1").tobytes())
        out.write(np.asarray(attrs[2], "<u2").tobytes())
        out.write(np.asarray(attrs[3], "u1").tobytes())
    os.replace(tmp, dest)
    return {"layers": len(layers), "segments": ns, "travels": ntr, "simplified": level, "segments_full": len(full[2][0])}


def filament_length_m(gcode: Path) -> float | None:
    """Total filament length from the header/footer '; filament used [mm] = a, b, ...' line, in metres."""
    key = "; filament used [mm] ="
    with open(gcode, "rb") as f:
        size = f.seek(0, 2)
        for lo, n in ((max(0, size - 262144), 262144), (0, 262144)):
            f.seek(lo)
            text = f.read(n).decode("utf-8", errors="replace")
            for line in text.splitlines():
                if line.startswith(key):
                    try:
                        return sum(float(v) for v in line[len(key):].split(",") if v.strip()) / 1000
                    except ValueError:
                        return None
    return None
