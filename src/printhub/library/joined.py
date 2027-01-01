"""The settings of single parts when a plate of another model joins as one piece (Add model, Combine plates).

A piece is one OrcaSlicer object. Its meshes can keep walls and infill of their own, and modifiers stay too, but layer height, brim, seam
and supports exist once per object: they stay when all its parts agree, else they are lost and `Joined.lost` names them.
"""
from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import unescape

from .part_settings import INSIDE, SUPPORT, WHOLE, PartPlan, check_edits, extras, is_mesh, label, metadata, read
from .parts import MarkedPiece, _read_settings, marked_pieces
from .strip import clean_settings
from .threemf import SUPPORT_SUBTYPES, ModelInfo, root_model_path


@dataclass
class Joined:
    values: dict = field(default_factory=dict)             # of the whole piece, by setting id
    meshes: dict[tuple[str, str], dict] = field(default_factory=dict)      # (object, part inside it) -> values, when they differ
    modifiers: dict[tuple[str, str], dict] = field(default_factory=dict)
    lost: list[str] = field(default_factory=list)          # settings its parts disagree on, in plain words


def parts_on(source: Path, plate: int) -> list[str]:
    """Ids (`oid#k`) of the build items of a 3MF's plate."""
    from .edits import _scan_items

    with zipfile.ZipFile(source) as z:
        items = _scan_items(z.read(root_model_path(z)))
        want = _read_settings(z).plates.get(plate)
    return [f"{it.oid}#{it.k}" for it in items if want is None or (it.oid, it.k) in want]


def _key(d: dict) -> str:
    return json.dumps(d, sort_keys=True)


def join_settings(source: Path, plate: int, plan: PartPlan, whole: dict | None = None, only: str | None = None) -> Joined:
    """`plan`: for the parts as they are in the file; `whole`: the user's settings for the joined piece; `only`: just this part of the plate."""
    out, whole = Joined(), whole if whole and plan.use else {}
    objects: dict[str, ET.Element | None] = {}
    if Path(source).suffix.lower() == ".3mf":
        root = clean_settings(source, plan)
        have = {ob.get("id"): ob for ob in root.findall("object")} if root is not None else {}
        objects = {oid: have.get(oid) for oid in dict.fromkeys(p.split("#")[0] for p in ([only] if only else parts_on(source, plate)))}
        own = {oid: read(metadata(ob))[0] if ob is not None else {} for oid, ob in objects.items()}
    else:
        own = {"1": plan.values("1", {})}
    for oid, values in own.items():
        inside = {k: v for k, v in values.items() if k in INSIDE}
        ob = objects.get(oid)
        kids = ob.findall("part") if ob is not None else []
        for p in kids:
            vals = read(metadata(p), inside=True)[0]
            if is_mesh(p):
                out.meshes[oid, p.get("id", "")] = {**inside, **vals}
            elif p.get("subtype") == "modifier_part":
                out.modifiers[oid, p.get("id", "")] = vals
        if not any(is_mesh(p) for p in kids):
            out.meshes[oid, ""] = inside
    split = {k for k in WHOLE if len({_key({k: v.get(k)}) for v in own.values()}) > 1}
    if split & set(SUPPORT):   # they only mean something together
        split |= {k for k in SUPPORT if any(k in v for v in own.values())}
    first = next(iter(own.values()), {})
    out.values = {k: v for k, v in first.items() if k in WHOLE and k not in split}
    out.lost = [label(k) for k in WHOLE if k in split and k not in whole]
    out.meshes = {at: {k: v for k, v in vals.items() if k not in whole} for at, vals in out.meshes.items()}
    if len({_key(v) for v in out.meshes.values()}) <= 1:
        out.values.update(next(iter(out.meshes.values()), {}))
        out.meshes = {}
    out.values = replace(plan, edits={"": whole}, skip=set()).values("", out.values)
    return out


def part_names(source: Path, info: ModelInfo) -> dict[str, str]:
    """{object id: name} of every part of a model, on any plate."""
    from .edits import _scan_items

    if Path(source).suffix.lower() != ".3mf":
        return {"1": next(iter(info.plates[0].objects), Path(source).stem)}
    with zipfile.ZipFile(source) as z:
        data, named = z.read(root_model_path(z)), _read_settings(z).names
    tags = {m.group(1).decode(): m.group(0) for m in re.finditer(rb'<object\b[^>]*?\sid="(\d+)"[^>]*>', data)}
    out = {}
    for oid in dict.fromkeys(it.oid for it in _scan_items(data)):
        own = re.search(rb'\sname="([^"]*)"', tags.get(oid, b""))
        out[oid] = named.get(oid) or (unescape(own.group(1).decode("utf-8", "replace"), {"&quot;": '"'}) if own else "") or f"Object {oid}"
    return out


def find_parts(raw: dict, names: dict[str, str]) -> dict[str, dict]:
    """Checked edits by object id, for settings given by part name (any case; every part called that) or id."""
    out: dict[str, dict] = {}
    for who, values in raw.items():
        ids = [oid for oid, n in names.items() if n.casefold() == str(who).strip().casefold()] or ([who] if who in names else [])
        if not ids:
            raise ValueError(f"no part is called {who}. This model has: {', '.join(dict.fromkeys(names.values()))}")
        for oid in ids:
            out[oid] = {**out.get(oid, {}), **values} if isinstance(values, dict) else values
    return check_edits(out)


def flat_settings(source: Path, plate: int) -> dict:
    """For the phone: what a model added to a plate brings along as one part, and what that loses."""
    j = join_settings(source, plate, PartPlan())
    names: dict = {}
    if Path(source).suffix.lower() == ".3mf":
        with zipfile.ZipFile(source) as z:
            names = _read_settings(z).part_names
    areas = [{"name": names.get(at) or "Area", "kind": kind, "values": v} for kind, group in (("mesh", j.meshes), ("modifier", j.modifiers))
             for at, v in group.items() if v]
    return {**({"part_settings": {"values": j.values, "areas": areas}} if j.values or areas else {}), **({"settings_lost": j.lost} if j.lost else {})}


def _mesh_values(joined: Joined, oid: str, part: str) -> dict:
    if (oid, part) in joined.meshes:
        return joined.meshes[oid, part]
    return next((v for (o, _p), v in joined.meshes.items() if o == oid), {}) if not part else {}


def pieces_of(source: Path, info: ModelInfo, plate: int) -> list[MarkedPiece]:
    """Every mesh of a plate, marks and modifiers included, where it stands on the plate."""
    return marked_pieces(source, info, plate, (0.0, 0.0, 0.0), every=True)


def needs_pieces(source: Path, info: ModelInfo, plate: int, joined: Joined, marks: bool) -> bool:
    return bool(joined.meshes or joined.modifiers or (marks and info.plate(plate).support_marks is not False) or "seam" in extras(source))


def join_pieces(pieces: list[MarkedPiece], joined: Joined, offset: tuple[float, float, float], marks: bool, only: str | None = None) -> list[MarkedPiece]:
    """The plate's meshes to keep apart in the joined piece, with their settings; [] when it may as well be one mesh."""
    out = []
    for p in pieces:
        oid = p.part.split("#")[0]
        if only and p.part != only:
            continue
        if p.subtype == "modifier_part":
            if (oid, p.mesh_id) not in joined.modifiers:
                continue
            values = joined.modifiers[oid, p.mesh_id]
        elif p.subtype in SUPPORT_SUBTYPES:
            if not marks:
                continue
            values = {}
        else:
            values = _mesh_values(joined, oid, p.mesh_id)
        place = [*p.transform[:9], *(p.transform[9 + i] - offset[i] for i in range(3))]
        out.append(replace(p, transform=place, settings=values, mesh=p.mesh if marks else p.without_support_paint()))
    worth = any(p.settings or p.subtype != "normal_part" or b"paint_supports=" in p.mesh or b"paint_seam=" in p.mesh for p in out)
    return out if worth else []
