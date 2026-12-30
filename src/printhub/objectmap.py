"""Objects on a G-code plate, for the view-only bed map.

Two label styles are read: Klipper `EXCLUDE_OBJECT_DEFINE/START/END` (outline and centre given),
and OrcaSlicer's `; printing object NAME id:N copy M` comments (`gcode_label_objects = 1`; the
outline is the convex hull of that object's extrusion). A file without labels gives no objects:
nothing is invented. Layers are 1-based, counted by `;LAYER_CHANGE`.
"""

from __future__ import annotations

import re

BED = [256, 256]
_DEFINE = re.compile(r"^EXCLUDE_OBJECT_DEFINE\s+NAME=(\S+)(.*)$")
_CENTER = re.compile(r"CENTER=\s*([-\d.]+)\s*,\s*([-\d.]+)")
_POLY = re.compile(r"POLYGON=(\[\[.*\]\])")
_NUM = re.compile(r"\[\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\]")
_COMMENT = re.compile(r"^; printing object (.+?) id:(\d+) copy (\d+)\s*$")
_COPY = re.compile(r"_id_\d+_copy_\d+$")
_X, _Y = re.compile(r"\bX(-?[\d.]+)"), re.compile(r"\bY(-?[\d.]+)")
_E_PLUS = re.compile(r"\bE(?!-)[\d.]*[1-9]")


def _num(v: float):
    return int(v) if float(v).is_integer() else round(v, 2)


def _hull(points: set[tuple[float, float]]) -> list[list]:
    pts = sorted(points)
    if len(pts) < 3:
        return [[_num(x), _num(y)] for x, y in pts]

    def half(seq):
        h: list = []
        for p in seq:
            while len(h) >= 2 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(p)
        return h
    ring = half(pts)[:-1] + half(reversed(pts))[:-1]
    return [[_num(x), _num(y)] for x, y in ring]


def _ranges(layers: list[int]) -> list[list[int]]:
    out: list[list[int]] = []
    for n in layers:
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        elif not out or n > out[-1][1]:
            out.append([n, n])
    return out


def parse_objects(text: str) -> dict:
    objs: dict[str, dict] = {}  # key -> object, in order of first sight
    layer = 0
    cur: str | None = None
    seen: dict[str, list[int]] = {}
    pts: dict[str, set] = {}

    def get(key: str, name: str) -> dict:
        if key not in objs:
            objs[key] = {"id": len(objs) + 1, "name": name, "center": None, "polygon": [], "_klipper": False}
            seen[key], pts[key] = [], set()
        return objs[key]

    for line in text.splitlines():
        if line.startswith("G1 "):
            if cur is not None and (pts_set := pts.get(cur)) is not None and _E_PLUS.search(line):
                mx, my = _X.search(line), _Y.search(line)
                if mx and my:
                    pts_set.add((float(mx.group(1)), float(my.group(1))))
        elif line.startswith(";LAYER_CHANGE"):
            layer += 1
        elif line.startswith("EXCLUDE_OBJECT_"):
            if m := _DEFINE.match(line):
                o = get(m.group(1), _COPY.sub("", m.group(1)))
                o["_klipper"] = True
                if c := _CENTER.search(m.group(2)):
                    o["center"] = [_num(float(c.group(1))), _num(float(c.group(2)))]
                if p := _POLY.search(m.group(2)):
                    o["polygon"] = [[_num(float(a)), _num(float(b))] for a, b in _NUM.findall(p.group(1))]
            elif line.startswith("EXCLUDE_OBJECT_START"):
                if m := re.search(r"NAME=(\S+)", line):
                    cur = m.group(1)
                    get(cur, _COPY.sub("", cur))
                    if not seen[cur] or seen[cur][-1] != layer:
                        seen[cur].append(layer)
            elif line.startswith("EXCLUDE_OBJECT_END"):
                cur = None
        elif line.startswith("; printing object"):
            if m := _COMMENT.match(line):
                key = f"{m.group(1)}#{m.group(2)}#{m.group(3)}"
                get(key, m.group(1))
                if cur is None or cur != key:
                    cur = key
                if not seen[key] or seen[key][-1] != layer:
                    seen[key].append(layer)
        elif line.startswith("; stop printing object"):
            cur = None

    out = []
    for key, o in objs.items():
        if not o["polygon"] and pts[key]:
            o["polygon"] = _hull(pts[key])
        if o["center"] is None and pts[key]:
            xs, ys = [p[0] for p in pts[key]], [p[1] for p in pts[key]]
            o["center"] = [_num((min(xs) + max(xs)) / 2), _num((min(ys) + max(ys)) / 2)]
        if o["center"] is None and o["polygon"]:
            xs, ys = [p[0] for p in o["polygon"]], [p[1] for p in o["polygon"]]
            o["center"] = [_num((min(xs) + max(xs)) / 2), _num((min(ys) + max(ys)) / 2)]
        out.append({"id": o["id"], "name": o["name"], "center": o["center"], "polygon": o["polygon"],
                    "layers": _ranges(seen[key])})
    names = [o["name"] for o in out]
    seen_n: dict[str, int] = {}
    for o in out:   # several objects with one name are copies of one part: number them
        if names.count(o["name"]) > 1:
            seen_n[o["name"]] = seen_n.get(o["name"], 0) + 1
            o["copy"], o["copies"] = seen_n[o["name"]], names.count(o["name"])
    return {"labelled": bool(out), "bed": list(BED), "total_layers": layer, "objects": out}


def objects_on_layer(parsed: dict, layer: int | None) -> list[int]:
    if not layer:
        return []
    return [o["id"] for o in parsed["objects"] if any(a <= layer <= b for a, b in o["layers"])]
