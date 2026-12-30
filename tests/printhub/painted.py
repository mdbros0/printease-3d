"""Test helper: a T-shaped model (two 15 mm wings, both needing support) whose designer marked one wing."""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
ENFORCE, BLOCK = "4", "8"          # paint_supports codes of a whole triangle
HALF, DEPTH, UNDER, TOP = 20, 10, 15, 20


def _tee():
    """(verts, tris, index of the first of the two triangles under the left wing): the T stands along x, y 0-DEPTH."""
    prof = [(-5, 0), (5, 0), (5, UNDER), (HALF, UNDER), (HALF, TOP), (-HALF, TOP), (-HALF, UNDER), (-5, UNDER)]
    n = len(prof)
    verts = [(x, 0, z) for x, z in prof] + [(x, DEPTH, z) for x, z in prof]
    tris = []
    for i in range(n):
        j = (i + 1) % n
        tris += [(i, j, n + j), (i, n + j, n + i)]
    cap = [(0, 1, 2), (0, 2, 7), (5, 6, 7), (5, 7, 2), (5, 2, 3), (5, 3, 4)]
    tris += list(cap) + [(n + a, n + c, n + b) for a, b, c in cap]
    return verts, tris, 6 * 2


def _box(x0, y0, z0, x1, y1, z1):
    v = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
    t = [(0, 2, 1), (1, 2, 3), (4, 5, 6), (5, 7, 6), (0, 1, 4), (1, 5, 4), (2, 6, 3), (3, 6, 7), (0, 4, 2), (2, 4, 6), (1, 3, 5), (3, 7, 5)]
    return v, t


def _mesh(verts, tris, codes=None):
    codes = codes or {}
    v = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in verts)
    t = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"' + (f' paint_supports="{codes[i]}"' if i in codes else "") + "/>"
                for i, (a, b, c) in enumerate(tris))
    return f"<mesh><vertices>{v}</vertices><triangles>{t}</triangles></mesh>"


def tee_3mf(path: Path, paint: str | None = BLOCK, helper: str | None = None, at=(128, 123), colour="#FF0000", name="tee",
            pair: float = 0, transform="1 0 0 0 1 0 0 0 1") -> Path:
    """A one-plate 3MF of the T standing at `at`. `paint`: the code under the LEFT wing. `helper`: subtype of an extra box part around the
    left wing's underside (support_blocker, support_enforcer or modifier_part). `pair`: a second, equally painted T this far along y in the
    SAME mesh. `transform`: the item's first nine numbers."""
    verts, tris, k = _tee()
    codes = {k: paint, k + 1: paint} if paint else {}
    if pair:
        n, m = len(verts), len(tris)
        verts = verts + [(x, y + pair, z) for x, y, z in verts]
        tris = tris + [(a + n, b + n, c + n) for a, b, c in tris]
        codes = {**codes, **{i + m: c for i, c in codes.items()}}
    objs = f'<object id="2" type="model">{_mesh(verts, tris, codes)}</object>'
    comps, parts = '<component objectid="2"/>', '<part id="2" subtype="normal_part"><metadata key="name" value="tee"/></part>'
    if helper:
        objs += f'<object id="3" type="model">{_mesh(*_box(-HALF - 1, -1, UNDER - 3, -5.5, DEPTH + 1, UNDER + 1))}</object>'
        comps += '<component objectid="3"/>'
        parts += f'<part id="3" subtype="{helper}"><metadata key="name" value="helper"/></part>'
    objs += f'<object id="1" type="model"><components>{comps}</components></object>'
    model = (f'<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xmlns="{CORE}"><metadata name="Application">BambuStudio-02.00.00.00</metadata>'
             f'<resources>{objs}</resources><build><item objectid="1" transform="{transform} {at[0]} {at[1]} 0" printable="1"/></build></model>')
    ms = (f'<?xml version="1.0" encoding="UTF-8"?><config><object id="1"><metadata key="name" value="{name}"/><metadata key="extruder" value="1"/>{parts}</object>'
          '<plate><metadata key="plater_id" value="1"/><model_instance><metadata key="object_id" value="1"/><metadata key="instance_id" value="0"/>'
          '</model_instance></plate></config>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    types = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
    ps = {"filament_colour": [colour], "filament_type": ["PLA"], "printable_area": ["0x0", "256x0", "256x256", "0x256"]}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in {"[Content_Types].xml": types, "_rels/.rels": rels, "3D/3dmodel.model": model,
                     "Metadata/model_settings.config": ms, "Metadata/project_settings.config": json.dumps(ps)}.items():
            z.writestr(n, b)
    return path


def painted_codes(path: Path) -> list[str]:
    """Every paint_supports code in a 3MF, whatever file it is in."""
    with zipfile.ZipFile(path) as z:
        return [c for n in z.namelist() if n.endswith(".model") for c in re.findall(r'\bpaint_supports="([^"]+)"', z.read(n).decode())]


def subtypes(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as z:
        return re.findall(r'subtype="(\w+)"', z.read("Metadata/model_settings.config").decode())
