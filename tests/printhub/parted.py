"""Test helper: a 3MF of real, printable boxes whose objects, meshes and modifiers have settings of their own."""
from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from threemf_build import _md

_CORNERS = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
_FACES = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]


@dataclass
class Vol:
    """One mesh of an object: boxes as (x, y, z, size)."""
    boxes: list[tuple[float, float, float, float]]
    settings: dict = field(default_factory=dict)
    subtype: str = "normal_part"
    attrs: str = ""          # extra attributes on every triangle


@dataclass
class Thing:
    name: str
    vols: list[Vol]
    settings: dict = field(default_factory=dict)
    at: tuple[float, float] = (0, 0)   # on the plate


def _mesh(v: Vol) -> str:
    verts = [(x + a * s, y + b * s, z + c * s) for x, y, z, s in v.boxes for a, b, c in _CORNERS]
    tris = [tuple(i + 8 * n for i in f) for n in range(len(v.boxes)) for f in _FACES]
    return ("<mesh><vertices>" + "".join(f'<vertex x="{a}" y="{b}" z="{c}"/>' for a, b, c in verts) + "</vertices><triangles>"
            + "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"{v.attrs}/>' for a, b, c in tris) + "</triangles></mesh>")


def boxes_3mf(path: Path, plates: list[list[Thing]], nozzle: str = "0.4", config: bool = True,
              filaments: tuple[str, ...] = ("#FF0000",), plate_entries: bool = True) -> Path:
    """Object ids are 10, 20, ... in order over all plates; their meshes 11, 12, ... Plates lie on a 200 mm grid like Bambu's."""
    objs, items, conf, plate_xml = [], [], [], []
    cols = max(1, int(-(-len(plates) ** 0.5 // 1)))
    oid = 0
    for n, things in enumerate(plates):
        inst = ""
        for t in things:
            oid += 10
            ids = [oid + 1 + i for i in range(len(t.vols))]
            objs += [f'<object id="{i}" type="model">{_mesh(v)}</object>' for i, v in zip(ids, t.vols)]
            objs.append(f'<object id="{oid}" name="{t.name}" type="model"><components>' + "".join(f'<component objectid="{i}"/>' for i in ids) + "</components></object>")
            row, col = divmod(n, cols)
            items.append(f'<item objectid="{oid}" transform="1 0 0 0 1 0 0 0 1 {t.at[0] + col * 240} {t.at[1] - row * 240} 0"/>')
            parts = "".join(f'<part id="{i}" subtype="{v.subtype}">{_md({"name": f"{t.name} {k}", **v.settings})}</part>' for k, (i, v) in enumerate(zip(ids, t.vols), 1))
            conf.append(f'<object id="{oid}">{_md({"name": t.name, "extruder": 1, **t.settings})}{parts}</object>')
            inst += f'<model_instance>{_md({"object_id": oid, "instance_id": 0})}</model_instance>'
        plate_xml.append(f'<plate>{_md({"plater_id": n + 1})}{inst}</plate>')
    core = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
    head = '<?xml version="1.0" encoding="UTF-8"?>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", f'{head}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr("_rels/.rels", f'{head}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        app = '<metadata name="Application">BambuStudio-02.00.00.00</metadata>' if config else ""
        z.writestr("3D/3dmodel.model", f'{head}<model unit="millimeter" xmlns="{core}">{app}<resources>{"".join(objs)}</resources><build>{"".join(items)}</build></model>')
        if config:
            z.writestr("Metadata/model_settings.config", f'{head}<config>{"".join(conf)}{"".join(plate_xml) if plate_entries else ""}</config>')
            z.writestr("Metadata/project_settings.config", json.dumps({"filament_colour": list(filaments), "filament_type": ["PLA"] * len(filaments), "nozzle_diameter": [nozzle]}))
    return Path(path)


# ---------------------------------------------------------------- reading the result

def measure(gcode: Path) -> dict[str, dict]:
    """What each labelled part got in a sliced G-code (copies are "name", "name 2", ...): `heights` its layer heights, `walls` per layer in
    its lower middle, `infill` mm of sparse infill per mm² and layer there, `brim` mm around it, `support` whether it has any,
    `box` x0, y0, x1, y1. Brim is printed outside the labels, so it counts for the part it is nearest to."""
    import math
    import re
    from collections import defaultdict
    length: dict = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))   # part -> z -> type -> mm
    heights: dict = defaultdict(set)
    box: dict = {}
    brim: list[tuple[float, float]] = []
    names: dict[str, str] = {}
    part, kind, x, y, z, h = None, "", 0.0, 0.0, 0.0, 0.0
    start = re.compile(r"; printing object (.*?) id:(\d+) copy (\d+)")
    for line in Path(gcode).read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("; printing object ") and (m := start.match(line)):
            key = f"{m[2]}/{m[3]}"
            if key not in names:
                same = sum(n.rsplit(" ", 1)[0] == m[1] or n == m[1] for n in names.values())
                names[key] = m[1] if not same else f"{m[1]} {same + 1}"
            part = names[key]
        elif line.startswith("; stop printing object"):
            part = None
        elif line.startswith(";TYPE:"):
            kind = line[6:]
        elif line.startswith(";Z:"):
            z = float(line[3:])
        elif line.startswith(";HEIGHT:"):
            h = round(float(line[8:]), 3)
        elif line.startswith(("G0 ", "G1 ", "G2 ", "G3 ")):
            w = {t[0]: float(t[1:]) for t in line.split(";")[0].split()[1:] if len(t) > 1}
            nx, ny = w.get("X", x), w.get("Y", y)
            if w.get("E", 0) > 0 and (nx, ny) != (x, y):
                if kind == "Brim":
                    brim.append((nx, ny))
                elif part:
                    length[part][z][kind] += math.dist((x, y), (nx, ny))
                    if kind == "Outer wall":
                        heights[part].add(h)
                        b = box.setdefault(part, [nx, ny, nx, ny])
                        box[part] = [min(b[0], nx), min(b[1], ny), max(b[2], nx), max(b[3], ny)]
            x, y = nx, ny
    out = {}
    for name, zs in length.items():
        tall = sorted(zz for zz, t in zs.items() if t.get("Outer wall"))
        mid = [zs[zz] for zz in tall if 0.3 * tall[-1] <= zz <= 0.6 * tall[-1]] or [zs[zz] for zz in tall]
        outer = sum(t["Outer wall"] for t in mid)
        b = box[name]
        area = max(1.0, (b[2] - b[0]) * (b[3] - b[1]))
        out[name] = {"heights": sorted(heights[name]), "walls": round(1 + sum(t["Inner wall"] for t in mid) / outer, 1),
                     "infill": round(sum(t["Sparse infill"] for t in mid) / len(mid) / area, 3), "brim": 0,
                     "support": any(k.startswith("Support") and v for t in zs.values() for k, v in t.items()), "box": [round(v, 1) for v in b]}
    for bx, by in brim:
        near = min(box, key=lambda n: math.hypot(max(box[n][0] - bx, 0, bx - box[n][2]), max(box[n][1] - by, 0, by - box[n][3])))
        out[near]["brim"] += 1
    return out
