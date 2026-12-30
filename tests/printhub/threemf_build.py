"""Test helper: write tiny Bambu/Prusa-style 3MFs (one tetrahedron per part)."""
from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import quoteattr

CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
PROD = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
SLIC3R = "http://schemas.slic3r.org/3mf/2017/06"


@dataclass
class Part:
    id: int
    extruder: int | None = None
    subtype: str = "normal_part"
    paint: list[str] = field(default_factory=lambda: [""])
    settings: dict = field(default_factory=dict)
    extra_attrs: dict[str, str] = field(default_factory=dict)   # extra attributes on every triangle


@dataclass
class Obj:
    id: int
    name: str
    extruder: int
    parts: list[Part]
    settings: dict = field(default_factory=dict)


_TRIS = [(0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)]
_VERTS = [(0, 0, 0), (10, 0, 0), (0, 10, 0), (0, 0, 10)]


def _mesh(parts: list[Part], attr: str) -> str:
    verts, tris = [], []
    for p in parts:
        base = len(verts)
        verts += [f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in _VERTS]
        for i, (a, b, c) in enumerate(_TRIS):
            code = p.paint[i] if i < len(p.paint) else ""
            extra = f' {attr}="{code}"' if code else ""
            more = "".join(f" {k}={quoteattr(str(v))}" for k, v in p.extra_attrs.items())
            tris.append(f'<triangle v1="{base + a}" v2="{base + b}" v3="{base + c}"{extra}{more}/>')
    return f"<mesh><vertices>{''.join(verts)}</vertices><triangles>{''.join(tris)}</triangles></mesh>"


def _md(d: dict, tag="metadata") -> str:
    return "".join(f"<{tag} key={quoteattr(str(k))} value={quoteattr(str(v))}/>" for k, v in d.items())


def build_3mf(path: Path, objects: list[Obj], plates: list[list[int]] | None = None,
              filaments: list[str] | None = None, app="BambuStudio-02.07.01.57",
              root="3D/3dmodel.model", prusa=False, reverse_parts=False, no_config=False,
              extra: dict[str, bytes] | None = None) -> Path:
    files: dict[str, str | bytes] = {}
    head = f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xmlns="{CORE}" xmlns:p="{PROD}" xmlns:slic3rpe="{SLIC3R}">'
    app_md = f'<metadata name="Application">{app}</metadata>' if app else ""
    res = []
    for o in objects:
        if prusa:
            res.append(f'<object id="{o.id}" name={quoteattr(o.name)} type="model">{_mesh(o.parts, "slic3rpe:mmu_segmentation")}</object>')
            continue
        comps = "".join(f'<component p:path="/3D/Objects/object_{o.id}.model" objectid="{p.id}"/>' for p in o.parts)
        res.append(f'<object id="{o.id}" name={quoteattr(o.name)} type="model"><components>{comps}</components></object>')
        inner = "".join(f'<object id="{p.id}" type="model">{_mesh([p], "paint_color")}</object>' for p in o.parts)
        files[f"3D/Objects/object_{o.id}.model"] = f'{head}<resources>{inner}</resources></model>'
    build = "".join(f'<item objectid="{o.id}"/>' for o in objects)
    files[root] = f'{head}{app_md}<resources>{"".join(res)}</resources><build>{build}</build></model>'
    files["_rels/.rels"] = (
        '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Target="/{root}" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')

    if not no_config and prusa:
        if filaments is not None:
            files["Metadata/Slic3r_PE.config"] = (f"; filament_colour = {';'.join(filaments)}\n"
                                                  f"; filament_type = {';'.join(['PLA'] * len(filaments))}\n")
        objs = []
        for o in objects:
            vols = "".join(
                f'<volume firstid="{i * 4}" lastid="{i * 4 + 3}">'
                + (f'<metadata type="volume" key="extruder" value="{p.extruder}"/>' if p.extruder else "")
                + "</volume>" for i, p in enumerate(o.parts))
            objs.append(f'<object id="{o.id}" instances_count="1"><metadata type="object" key="name" value={quoteattr(o.name)}/>'
                        f'<metadata type="object" key="extruder" value="{o.extruder}"/>{vols}</object>')
        files["Metadata/Slic3r_PE_model.config"] = f'<?xml version="1.0"?><config>{"".join(objs)}</config>'
    elif not no_config:
        if filaments is not None:
            files["Metadata/project_settings.config"] = json.dumps({
                "filament_colour": filaments, "filament_type": ["PLA"] * len(filaments), "layer_height": "0.2"})
        out = []
        for o in objects:
            parts = list(reversed(o.parts)) if reverse_parts else o.parts
            ps = "".join(
                f'<part id="{p.id}" subtype="{p.subtype}"><metadata key="name" value="part{p.id}"/>'
                + (f'<metadata key="extruder" value="{p.extruder}"/>' if p.extruder is not None else "")
                + _md(p.settings) + "</part>" for p in parts)
            out.append(f'<object id="{o.id}"><metadata key="name" value={quoteattr(o.name)}/>'
                       f'<metadata key="extruder" value="{o.extruder}"/>{_md(o.settings)}{ps}</object>')
        for n, ids in enumerate(plates or [], 1):
            inst = "".join(f'<model_instance><metadata key="object_id" value="{i}"/><metadata key="instance_id" value="0"/></model_instance>'
                           for i in ids)
            out.append(f'<plate><metadata key="plater_id" value="{n}"/><metadata key="plater_name" value=""/>'
                       '<metadata key="locked" value="false"/><metadata key="filament_maps" value="1"/>'
                       '<metadata key="print_sequence" value="by_layer"/><metadata key="bed_type" value="auto"/>'
                       f'<metadata key="nozzle_diameters" value="0.4"/>{inst}</plate>')
        files["Metadata/model_settings.config"] = f'<?xml version="1.0"?><config>{"".join(out)}</config>'

    path = Path(path)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in {**files, **(extra or {})}.items():
            z.writestr(name, data)
    return path
