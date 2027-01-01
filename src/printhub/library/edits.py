"""Per-plate single-plate extract, the phone's part edits, arrange, and G-code position checks.

Frames (see parts.py): the phone and `PartInfo` work in the G-code frame of the single-plate 3MF
that `extract_plate` builds (bed 0-256). That file itself holds translations shifted by -SHIFT,
because the CLI adds SHIFT back in the G-code; its project settings name the CC2's bed and nothing else:

    G-code xy = extracted-file xy + SHIFT = original-file xy - plate grid origin

Slicing plate N > 1 of a multi-plate file directly silently drops parts near the plate's left
edge, so every multi-plate slice (and every edited slice) goes through `extract_plate` first.

Transforms are 3MF row-vector order (`p' = p * R + t`). The phone's 4x4 row-major matrix keeps
the translation in the last row. Z is always recomputed: the part's lowest full-mesh vertex at 0.
"""
from __future__ import annotations

import copy
import json
import math
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path
from xml.sax.saxutils import quoteattr
from xml.etree import ElementTree as ET

import numpy as np

from .. import defaults
from .part_settings import PartPlan, write
from .parts import ASSUMED_BED, BED_SETTINGS, GAP, IDENT12, SHIFT, MarkedPiece, _apply, _mat, _Model, _read_settings, plate_origin
from .strip import CHUNK, strip_3mf
from .threemf import ModelInfo, ThreeMFError, root_model_path

PROJECT = "Metadata/project_settings.config"
SIDECAR = "Metadata/printhub_parts.json"   # part ids of the items in file order (written by extract/apply)
MODEL_TYPES = {"outer wall", "inner wall", "overhang wall", "sparse infill", "internal solid infill",
               "top surface", "bottom surface", "bridge", "internal bridge", "gap infill", "solid infill"}
TOLERANCE = 1.0       # mm, position check and dropped-part check (spec 5.10.4)
NO_PRINT = (246.0, 0.0, 256.0, 20.0)   # x0, y0, x1, y1 of the CC2's no-print corner
BED = 256.0
MAX_COPIES = 50       # build items of one object on a plate (the original items included)
MAX_PARTS = 200       # parts in one request

_ITEM = re.compile(rb"<item\b[^>]*/>")
_OID = re.compile(rb'\bobjectid="(\d+)"')
_TRANSFORM = re.compile(rb'\btransform="([^"]*)"')


# ---------------------------------------------------------------- request validation

_CLONE = re.compile(r"^(\d+)#(\d+)$")
_ADDED = re.compile(r"^\+([0-9a-f]{12})#(\d+)$")   # an instance of another library model put on this plate


def added_model(pid: str) -> str | None:
    """Library model id of an added-model part id (`+<model>#k`), else None."""
    m = _ADDED.match(pid)
    return m.group(1) if m and int(m.group(2)) < MAX_COPIES else None


@dataclass
class AddedModel:
    """Another library model on this plate: its file, info and name. All its plate-1 items travel as one rigid part."""
    source: Path
    info: ModelInfo
    name: str
    plate: int | None = None   # which of its plates (Combine plates); None = the first
    plan: PartPlan | None = None   # what to do with the settings of its own parts (Combine plates); None = as for the plate it joins
    only: str | None = None    # just this part of that plate


def is_copy_id(pid: str, valid_ids) -> bool:
    """A copy of a plate's part: `oid#k` of an object that has a part on the plate, with k below MAX_COPIES."""
    m = _CLONE.match(pid)
    return bool(m) and int(m.group(2)) < MAX_COPIES and any(v.split("#")[0] == m.group(1) for v in valid_ids)


def validate_parts(parts, valid_ids: set[str] | None = None) -> list[dict]:
    """Normalised copy of a request's `parts` ([{id, include, transform?}]); ValueError on bad content.
    With `valid_ids` (the plate's part ids) unknown ids are rejected (but `oid#k` copies of a plate
    object are accepted, see `is_copy_id`) and at least one part must be included. `transform` is 16 finite numbers (4x4 row-major, translation in the last row)."""
    if not isinstance(parts, list):
        raise ValueError("parts must be a list")
    if len(parts) > MAX_PARTS:
        raise ValueError(f"at most {MAX_PARTS} parts on a plate")
    out, seen = [], set()
    for p in parts:
        if not isinstance(p, dict):
            raise ValueError("each part must be an object")
        pid = p.get("id")
        if not isinstance(pid, str) or not pid:
            raise ValueError("each part needs an id")
        if pid in seen:
            raise ValueError(f"part {pid} is listed twice")
        seen.add(pid)
        if valid_ids is not None and pid not in valid_ids and not is_copy_id(pid, valid_ids) and added_model(pid) is None:
            raise ValueError(f"unknown part {pid}")
        include = p.get("include", True)
        if not isinstance(include, bool):
            raise ValueError(f"part {pid}: include must be true or false")
        tr = p.get("transform")
        if tr is not None:
            if (not isinstance(tr, list) or len(tr) != 16
                    or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in tr)):
                raise ValueError(f"part {pid}: transform must be 16 finite numbers")
            tr = [float(v) for v in tr]
            if any(abs(tr[i]) > 1e-6 for i in (3, 7, 11)) or abs(tr[15] - 1) > 1e-6:
                raise ValueError(f"part {pid}: transform must be an affine 4x4 matrix")
            r = np.array([tr[0:3], tr[4:7], tr[8:11]])
            if abs(np.linalg.det(r)) < 1e-9:
                raise ValueError(f"part {pid}: transform is not invertible")
        part = {"id": pid, "include": include, "transform": tr}
        colour = p.get("colour")
        if colour is not None:
            if isinstance(colour, bool) or not isinstance(colour, int) or not 1 <= colour <= 16:
                raise ValueError(f"part {pid}: colour must be a filament number 1-16")
            part["colour"] = colour
        out.append(part)
    if valid_ids is not None and not any(p["include"] for p in out):
        raise ValueError("Include at least one part")
    return out


def to12(m: list[float]) -> list[float]:
    """4x4 row-major (translation last row) -> the 3MF's 12 numbers."""
    return [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10], m[12], m[13], m[14]]


def to16(m: list[float]) -> list[float]:
    return [m[0], m[1], m[2], 0.0, m[3], m[4], m[5], 0.0, m[6], m[7], m[8], 0.0, m[9], m[10], m[11], 1.0]


# ---------------------------------------------------------------- 3MF items

@dataclass
class _Item:
    index: int
    oid: str
    k: int                 # ordinal among items of the same object (the part id's "#k")
    tr: list[float]        # 12 numbers


def _scan_items(data: bytes) -> list[_Item]:
    tail = data[data.rfind(b"<build"):]
    seen: dict[str, int] = {}
    items = []
    for i, m in enumerate(_ITEM.finditer(tail)):
        tag = m.group(0)
        oid = _OID.search(tag).group(1).decode()
        t = _TRANSFORM.search(tag)
        k = seen.get(oid, 0)
        seen[oid] = k + 1
        items.append(_Item(i, oid, k, _mat(t.group(1).decode() if t else None)))
    return items


def _fmt(tr: list[float]) -> str:
    return " ".join(f"{v:.10g}" for v in tr)


def _rewrite(src: Path, dst: Path, items: list[_Item], ops: dict[int, list[float] | None], ids: list[str],
             plate: int | list[int] | None = None, extract: bool = False) -> Path:
    """Copy `src` to `dst` with build items re-transformed (`ops[index]` = 12 numbers) or removed (None).
    Removed items also leave the plate and assemble lists of model_settings.config; the remaining
    instances are renumbered 0.. per object. `plate` keeps only that plate, renumbered 1. `ids` are the
    part ids of the kept items, in order (sidecar file). `extract` makes it a file the CLI
    slices where it stands: the bed's size, a plate entry listing the items if it has none, and the stamp of a project file."""
    kept = [it for it in items if ops.get(it.index, True) is not None]
    renum: dict[tuple[str, int], int] = {}
    count: dict[str, int] = {}
    for it in kept:
        renum[(it.oid, it.k)] = count.get(it.oid, 0)
        count[it.oid] = count.get(it.oid, 0) + 1

    def fix_item(m: re.Match, counter: list[int]) -> bytes:
        i = counter[0]
        counter[0] += 1
        op = ops.get(i, True)
        if op is None:
            return b""
        if op is True:
            return m.group(0)
        tag, t = m.group(0), _fmt(op).encode()
        if _TRANSFORM.search(tag):
            return _TRANSFORM.sub(lambda _: b'transform="' + t + b'"', tag)
        return tag[:-2].rstrip() + b' transform="' + t + b'"/>'

    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zo:
        rp = root_model_path(zi)
        prusa = any(n.startswith("Metadata/Slic3r_PE") for n in zi.namelist())   # its colours are read only from a file of its own kind
        if extract:
            zo.writestr(PROJECT, json.dumps(BED_SETTINGS), zipfile.ZIP_DEFLATED)
            if "Metadata/model_settings.config" not in zi.namelist() and not prusa:
                zo.writestr("Metadata/model_settings.config", _add_plate(b"<config/>", list(renum.values()), kept), zipfile.ZIP_DEFLATED)
        for info in zi.infolist():
            name = info.filename
            if info.is_dir() or name == SIDECAR or (extract and name == PROJECT):
                continue
            if name == rp:
                data = zi.read(name)
                if extract and not prusa:
                    data = _stamp(data)
                cut = data.rfind(b"<build")
                data = data[:cut] + _ITEM.sub(lambda m, c=[0]: fix_item(m, c), data[cut:])
                zo.writestr(name, data, zipfile.ZIP_DEFLATED)
            elif name == "Metadata/model_settings.config":
                data = _fix_settings(zi.read(name), renum, plate)
                zo.writestr(name, _add_plate(data, list(renum.values()), kept) if extract else data, zipfile.ZIP_DEFLATED)
            else:
                out_info = zipfile.ZipInfo(name, info.date_time)
                out_info.compress_type = zipfile.ZIP_DEFLATED
                with zi.open(info) as f, zo.open(out_info, "w", force_zip64=True) as w:
                    shutil.copyfileobj(f, w, CHUNK)
        zo.writestr(SIDECAR, json.dumps({"ids": ids}), zipfile.ZIP_DEFLATED)
    return dst


_APP = re.compile(rb'<metadata\s+name="Application"\s*>([^<]*)</metadata>')


def _stamp(root_model: bytes) -> bytes:
    """`root_model` saved by a slicer whose plates the CLI honours; it re-arranges a file of any other program."""
    m = _APP.search(root_model)
    if m and m.group(1).startswith((b"BambuStudio", b"OrcaSlicer")):
        return root_model
    if m:
        root_model = root_model[:m.start()] + root_model[m.end():]
    at = root_model.index(b">", root_model.index(b"<model")) + 1
    return root_model[:at] + b'<metadata name="Application">BambuStudio-02.00.00.00</metadata>' + root_model[at:]


def _add_plate(xml: bytes, numbers: list[int], kept: list[_Item]) -> bytes:
    """`xml` (a model_settings.config) with plate 1 holding the items `kept`, each with its instance number, unless it has plates."""
    root = ET.fromstring(xml)
    if root.find("plate") is not None:
        return xml
    pl = ET.SubElement(root, "plate")
    ET.SubElement(pl, "metadata", key="plater_id", value="1")
    for it, k in zip(kept, numbers):
        mi = ET.SubElement(pl, "model_instance")
        ET.SubElement(mi, "metadata", key="object_id", value=str(it.oid))
        ET.SubElement(mi, "metadata", key="instance_id", value=str(k))
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _fix_settings(xml: bytes, renum: dict[tuple[str, int], int], plate: int | list[int] | None) -> bytes:
    root = ET.fromstring(xml)

    def md(el):
        return {m.get("key"): m for m in el.findall("metadata") if m.get("key")}

    keep = [plate] if isinstance(plate, int) else plate
    first = None
    for pl in list(root.findall("plate")):
        if keep is not None:
            pid = md(pl).get("plater_id")
            if pid is None or pid.get("value") not in {str(p) for p in keep}:
                root.remove(pl)
                continue
            if first is not None:   # a further kept plate: its instances join the first one
                for mi in pl.findall("model_instance"):
                    first.append(mi)
                root.remove(pl)
                continue
            pid.set("value", "1")
            first = pl
    for pl in root.findall("plate"):
        for mi in list(pl.findall("model_instance")):
            m = md(mi)
            key = (m["object_id"].get("value"), int(m["instance_id"].get("value", "0")) if "instance_id" in m else 0)                 if "object_id" in m else None
            if key is None or key not in renum:
                pl.remove(mi)
            elif "instance_id" in m:
                m["instance_id"].set("value", str(renum[key]))
    for asm in root.findall("assemble"):
        for ai in list(asm.findall("assemble_item")):
            key = (ai.get("object_id", ""), int(ai.get("instance_id", "0") or 0))
            if key not in renum:
                asm.remove(ai)
            else:
                ai.set("instance_id", str(renum[key]))
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def resolve_added(lib, parts: list[dict]) -> dict[str, AddedModel]:
    """The other library models the included `+model#k` parts come from (ValueError says what is wrong with one)."""
    from .parts import MULTICOLOUR

    out: dict[str, AddedModel] = {}
    for p in parts:
        mid = added_model(p["id"])
        if mid is None or mid in out or not p["include"]:
            continue
        m = lib.get(mid)
        if m is None:
            raise ValueError("a model added to this plate is no longer in the library")
        info = lib.info(m)
        if m["status"] != "ready" or info is None:
            raise ValueError(f"{m.get('name') or 'an added model'} is not ready yet")
        if any(len(pl.colours) > 1 for pl in info.plates[:1]):
            raise ValueError(MULTICOLOUR)
        out[mid] = AddedModel(lib.source_path(m), info, m.get("name") or "model")
    return out


def add_copies(src: Path, dst: Path, copy_ids: list[str]) -> Path:
    """`src` with one more build item (same object, same pose) per id of `copy_ids` (`oid#k`), appended after
    the existing items and given plate and assemble entries like the object's first item. The sidecar lists
    the new ids after the old ones; their `k` here is only a label, the real instance number is the item order."""
    with zipfile.ZipFile(src) as z:
        rp = root_model_path(z)
        items = _scan_items(z.read(rp))
        ids = _ids_of(z, items)
    first: dict[str, _Item] = {}
    count: dict[str, int] = {}
    for it in items:
        first.setdefault(it.oid, it)
        count[it.oid] = count.get(it.oid, 0) + 1
    new = sorted(copy_ids, key=lambda c: (int(c.split("#")[0]), int(c.split("#")[1])))
    added: list[tuple[str, int]] = []
    tags = b""
    for cid in new:
        oid = cid.split("#")[0]
        if oid not in first:
            raise ValueError(f"unknown part {cid}")
        added.append((oid, count[oid]))
        count[oid] += 1
        tags += f'<item objectid="{oid}" transform="{_fmt(first[oid].tr)}" printable="1"/>'.encode()
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zo:
        for info in zi.infolist():
            name = info.filename
            if info.is_dir() or name == SIDECAR:
                continue
            data = zi.read(name)
            if name == rp:
                cut = data.rfind(b"</build>")
                data = data[:cut] + tags + data[cut:]
            elif name == "Metadata/model_settings.config":
                data = _add_instances(data, added)
            zo.writestr(info.filename, data, zipfile.ZIP_DEFLATED)
        zo.writestr(SIDECAR, json.dumps({"ids": ids + new}), zipfile.ZIP_DEFLATED)
    return dst


def _add_instances(xml: bytes, added: list[tuple[str, int]]) -> bytes:
    """Plate `model_instance` and assemble entries for new instances (object id, instance number)."""
    root = ET.fromstring(xml)
    for pl in root.findall("plate"):
        for oid, k in added:
            for mi in pl.findall("model_instance"):
                md = {m.get("key"): m for m in mi.findall("metadata")}
                if md.get("object_id") is not None and md["object_id"].get("value") == oid:
                    new = copy.deepcopy(mi)
                    for m in new.findall("metadata"):
                        if m.get("key") == "instance_id":
                            m.set("value", str(k))
                        elif m.get("key") == "identify_id":
                            m.set("value", str(int(m.get("value", "0") or 0) + 1000 + k))
                    pl.append(new)
                    break
    for asm in root.findall("assemble"):
        for oid, k in added:
            for ai in asm.findall("assemble_item"):
                if ai.get("object_id") == oid:
                    new = copy.deepcopy(ai)
                    new.set("instance_id", str(k))
                    asm.append(new)
                    break
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def add_models(src: Path, dst: Path, added: dict[str, AddedModel], ids: list[str], extruders: dict[str, int],
               keep_order: bool = False, keep_support_marks: bool = True, plan: PartPlan | None = None, lost: list | None = None) -> Path:
    """`src` with the added models' objects (one new object per model, the mesh flattened and centred on its
    footprint, lowest point at z 0) and one build item per id of `ids` (`+model#k`), standing at the bed centre.
    A model with support marks, a painted seam or areas with settings of their own keeps its separate meshes as parts of that object
    instead, so those stay on them (support marks unless `keep_support_marks` is off). Each object gets plate and settings entries;
    `extruders[model]` is its (already mapped) extruder. `plan`: which settings of single parts to use, its edits under `+model`;
    `lost` is told what a model's parts disagree on: [{"where", "names"}]."""
    from .joined import join_pieces, join_settings, needs_pieces, pieces_of
    from .parts import flatten_model

    with zipfile.ZipFile(src) as z:
        rp = root_model_path(z)
        data = z.read(rp)
        items = _scan_items(z.read(rp))
        old_ids = _ids_of(z, items)
        has_config = "Metadata/model_settings.config" in z.namelist()
    top = max([int(m) for m in re.findall(rb'<object\b[^>]*?\bid="(\d+)"', data)] + [0])
    # keep_order: the objects and items follow `ids` (one-at-a-time printing goes in that order)
    order = list(ids) if keep_order else sorted(ids, key=lambda c: (c.split("#")[0], int(c.split("#")[1])))
    oid_of: dict[str, int] = {}
    meshes = b""
    parts_of: dict[int, list[tuple[int, MarkedPiece]]] = {}   # object -> its parts (id, mesh), for a model kept in separate meshes
    values_of: dict[int, dict] = {}   # object -> its own settings
    read_once: dict = {}
    all_pieces: dict[tuple, list[MarkedPiece]] = {}
    plan = plan or PartPlan()
    for pid in order:
        mid = added_model(pid)
        if mid is None or mid not in added:
            raise ValueError(f"unknown model for part {pid}")
        if mid in oid_of:
            continue
        am = added[mid]
        flat = flatten_model(am.source, am.info, plate=am.plate, only=am.only, cache=read_once)
        n = am.plate if am.plate is not None else am.info.plates[0].index
        own = am.plan or replace(plan, edits={}, marks=keep_support_marks)
        joined = join_settings(am.source, n, own, plan.edits.get(f"+{mid}"), am.only)
        if joined.lost and lost is not None:
            lost.append({"where": am.name, "names": joined.lost})
        pieces = []
        if needs_pieces(am.source, am.info, n, joined, keep_support_marks):
            if (am.source, n) not in all_pieces:
                all_pieces[am.source, n] = pieces_of(am.source, am.info, n)
            pieces = join_pieces(all_pieces[am.source, n], joined, flat.offset, keep_support_marks, am.only)
        values_of[top + len(pieces) + 1] = joined.values
        if pieces:
            comps, kids = b"", []
            for p in pieces:
                top += 1
                kids.append((top, p))
                meshes += f'<object id="{top}" type="model">'.encode() + p.mesh + b"</object>"
                comps += f'<component objectid="{top}" transform="{_fmt(p.transform)}"/>'.encode()
            top += 1
            oid_of[mid] = top
            parts_of[top] = kids
            meshes += f'<object id="{top}" name={quoteattr(am.name)} type="model"><components>'.encode() + comps + b"</components></object>"
            continue
        top += 1
        oid_of[mid] = top
        verts = "".join(f'<vertex x="{x:.5f}" y="{y:.5f}" z="{z_:.5f}"/>' for x, y, z_ in flat.verts)
        tris = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in flat.tris)
        meshes += (f'<object id="{top}" name={quoteattr(added[mid].name)} type="model"><mesh><vertices>{verts}</vertices>'
                   f'<triangles>{tris}</triangles></mesh></object>').encode()
    if not has_config and (parts_of or any(values_of.values())):   # without one a blocker could not be told from the model
        has_config, new_config = True, b"<config/>"
    else:
        new_config = None
    pose = _fmt([1, 0, 0, 0, 1, 0, 0, 0, 1, 128 - SHIFT[0], 128 - SHIFT[1], 0])
    tags = b"".join(f'<item objectid="{oid_of[added_model(pid)]}" transform="{pose}" printable="1"/>'.encode() for pid in order)
    count: dict[int, int] = {}
    inst = []
    for pid in order:
        o = oid_of[added_model(pid)]
        inst.append((o, count.get(o, 0)))
        count[o] = count.get(o, 0) + 1
    objs = [(o, added[m].name, extruders.get(m, 1)) for m, o in oid_of.items()]
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zo:
        if new_config:
            zo.writestr("Metadata/model_settings.config", _add_objects(new_config, objs, inst, parts_of, values_of), zipfile.ZIP_DEFLATED)
        for info in zi.infolist():
            name = info.filename
            if info.is_dir() or name == SIDECAR:
                continue
            blob = zi.read(name)
            if name == rp:
                a = blob.rfind(b"</resources>")
                blob = blob[:a] + meshes + blob[a:]
                b = blob.rfind(b"</build>")
                blob = blob[:b] + tags + blob[b:]
            elif name == "Metadata/model_settings.config":
                blob = _add_objects(blob, objs, inst, parts_of, values_of)
            zo.writestr(name, blob, zipfile.ZIP_DEFLATED)
        zo.writestr(SIDECAR, json.dumps({"ids": old_ids + order}), zipfile.ZIP_DEFLATED)
    return dst


def _add_objects(xml: bytes, objs: list[tuple[int, str, int]], inst: list[tuple[int, int]],
                 parts_of: dict[int, list[tuple[int, MarkedPiece]]], values_of: dict[int, dict]) -> bytes:
    root = ET.fromstring(xml)
    first_plate = next(iter(root.findall("plate")), None)
    at = list(root).index(first_plate) if first_plate is not None else len(root)
    for k, (oid, name, ext) in enumerate(objs):
        o = ET.Element("object", id=str(oid))
        ET.SubElement(o, "metadata", key="name", value=name)
        ET.SubElement(o, "metadata", key="extruder", value=str(ext))
        for k_, v in write(values_of.get(oid, {})).items():
            ET.SubElement(o, "metadata", key=k_, value=v)
        for pid, p in parts_of.get(oid, []):
            part = ET.SubElement(o, "part", id=str(pid), subtype=p.subtype)
            ET.SubElement(part, "metadata", key="name", value=p.name or (name if p.subtype == "normal_part" else p.subtype.replace("_", " ")))
            for k_, v in write(p.settings).items():
                ET.SubElement(part, "metadata", key=k_, value=v)
        root.insert(at + k, o)
    if first_plate is not None:
        for oid, k in inst:
            mi = ET.SubElement(first_plate, "model_instance")
            ET.SubElement(mi, "metadata", key="object_id", value=str(oid))
            ET.SubElement(mi, "metadata", key="instance_id", value=str(k))
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _plate_item_set(z: zipfile.ZipFile, plate: int):
    s = _read_settings(z)
    return s.plates.get(plate), s


def _sub(m: list[float], dx: float, dy: float) -> list[float]:
    out = list(m)
    out[9] -= dx
    out[10] -= dy
    return out


# ---------------------------------------------------------------- extract

def extract_plate(stripped: Path, out: Path, plate: int, origin: tuple[float, float] | None = None) -> Path:
    """Single-plate copy of one plate of a (stripped) 3MF: other plates' items and their plate and
    assemble entries removed, instances renumbered, the plate renumbered 1, kept items moved by
    -(origin + SHIFT) so that G-code xy = the designer's plate-relative xy.

    `origin` is the plate's grid origin on the file's own bed (`parts.plate_origin(source, info, plate)`);
    a stripped file no longer has `printable_area`, so without it a 200 mm bed is assumed."""
    return extract_plates(stripped, out, [(plate, origin)])


def extract_plates(stripped: Path, out: Path, plates: list[tuple[int, tuple[float, float] | None]]) -> Path:
    """`extract_plate` for several plates at once (Combine plates): the items of every listed plate, each moved
    by its own plate's origin, all on plate 1. Items keep the file's order."""
    stripped, out = Path(stripped), Path(out)
    with zipfile.ZipFile(stripped) as z:
        rp = root_model_path(z)
        items = _scan_items(z.read(rp))
        settings = _read_settings(z)
        cols = max(1, math.ceil(math.sqrt(max(1, len(settings.plates)))))
        shift: dict[tuple[str, int], tuple[float, float]] = {}
        everything = None
        for plate, origin in plates:
            want = settings.plates.get(plate)
            if want is None and settings.plates and plate not in settings.plates:
                raise ThreeMFError(f"no plate {plate} in this model")
            if origin is None:
                row, col = divmod(max(1, plate) - 1, cols)
                origin = (col * ASSUMED_BED * GAP, -row * ASSUMED_BED * GAP)
            d = (origin[0] + SHIFT[0], origin[1] + SHIFT[1])
            if want is None:
                everything = d
            else:
                for key in want:
                    shift.setdefault(key, d)
    ops: dict[int, list[float] | None] = {}
    ids = []
    for it in items:
        d = everything if everything is not None else shift.get((it.oid, it.k))
        if d is None:
            ops[it.index] = None
        else:
            ops[it.index] = _sub(it.tr, *d)
            ids.append(f"{it.oid}#{it.k}")
    keep = [p for p, _ in plates] if settings.plates else None
    return _rewrite(stripped, out, items, ops, ids, keep, extract=True)


# ---------------------------------------------------------------- edits

def _ids_of(z: zipfile.ZipFile, items: list[_Item]) -> list[str]:
    if SIDECAR in z.namelist():
        ids = json.loads(z.read(SIDECAR)).get("ids")
        if isinstance(ids, list) and len(ids) == len(items):
            return [str(i) for i in ids]
    return [f"{it.oid}#{it.k}" for it in items]


def _bounds(verts: np.ndarray, m12: list[float]) -> np.ndarray:
    w = _apply(m12, verts)
    return np.concatenate([w.min(axis=0), w.max(axis=0)])


def apply_edits(extracted: Path, out: Path, source_info: ModelInfo, plate: int, parts: list[dict],
                added: dict[str, AddedModel] | None = None, extruder_map: dict[int, int] | None = None,
                keep_support_marks: bool = True, plan: PartPlan | None = None, lost: list | None = None) -> list[list[float]]:
    """Write `out` = `extracted` with the phone's edits: skipped parts removed (item, plate instance and
    assemble entry), kept parts given their transform (G-code frame -> file frame by -SHIFT) with z set so
    the lowest vertex of the FULL mesh is at 0. A part without `transform` keeps its pose (z still dropped).
    Parts the request does not list are left alone. Ids `oid#k` beyond the plate's own items are copies (more
    build items of that object); ids `+model#k` are instances of another library model (`added`), whose
    extruder is the part's `colour` (default 1) through `extruder_map`; they bring their support marks along
    unless `keep_support_marks` is off (the plate's own were kept or removed by `strip_3mf`), and the settings of their parts as `plan` and `lost` say (see `add_models`). Returns the expected model footprint
    `[minx, miny, maxx, maxy]` (G-code frame) of each included part, in request order."""
    source_info.plate(plate)
    parts = validate_parts(parts)
    extracted, out = Path(extracted), Path(out)
    added = added or {}
    with zipfile.ZipFile(extracted) as z:
        ids = _ids_of(z, _scan_items(z.read(root_model_path(z))))
    for p in parts:
        if p["id"] not in ids and not is_copy_id(p["id"], ids) and added_model(p["id"]) is None:
            raise ValueError(f"unknown part {p['id']}")
    parts = [p for p in parts if p["id"] in ids or p["include"]]   # a skipped copy simply does not exist
    wanted = [p["id"] for p in parts if p["id"] not in ids and added_model(p["id"]) is None]
    foreign = [p["id"] for p in parts if p["id"] not in ids and added_model(p["id"]) is not None]
    base, temps = extracted, []
    if wanted:   # copies: more build items of the same object
        base = add_copies(base, out.with_name(out.stem + ".copies.3mf"), wanted)
        temps.append(base)
    if foreign:   # another model: a new object and its items
        extr: dict[str, int] = {}
        for p in parts:
            mid = added_model(p["id"])
            if mid is not None and p["id"] in foreign and mid not in extr:
                c = p.get("colour", 1)
                extr[mid] = (extruder_map or {}).get(c, c)
        base = add_models(base, out.with_name(out.stem + ".models.3mf"), added, foreign, extr,
                          keep_support_marks=keep_support_marks, plan=plan, lost=lost)
        temps.append(base)
    with zipfile.ZipFile(base) as z:
        items = _scan_items(z.read(root_model_path(z)))
        ids = _ids_of(z, items)
    index = {pid: i for i, pid in enumerate(ids)}
    model = _Model(base)
    try:
        ops: dict[int, list[float] | None] = {}
        foot: list[list[float]] = []
        for p in parts:
            it = items[index[p["id"]]]
            if not p["include"]:
                ops[it.index] = None
                continue
            verts = model.object_mesh(it.oid)[0]
            if not len(verts):
                raise ValueError(f"part {p['id']} has no geometry")
            m = to12(p["transform"]) if p["transform"] else _sub(it.tr, -SHIFT[0], -SHIFT[1])   # G-code frame
            m[11] = 0.0   # z is recomputed from the full mesh
            m[11] = -float(_apply(m, verts)[:, 2].min())
            b = _bounds(verts, m)
            foot.append([round(float(v), 3) for v in (b[0], b[1], b[3], b[4])])
            ops[it.index] = _sub(m, SHIFT[0], SHIFT[1])
    finally:
        model.close()
    kept_ids = [pid for pid, it in zip(ids, items) if ops.get(it.index, True) is not None]
    _rewrite(base, out, items, ops, kept_ids)
    for t in temps:
        t.unlink(missing_ok=True)
    return foot


# ---------------------------------------------------------------- G-code checks

def model_points(parsed) -> np.ndarray:
    """(n, 2) segment end points of the model line types from a `toolpath.parse` result."""
    types, _layers, seg, attrs, _trav = parsed
    if not len(attrs[0]):
        return np.zeros((0, 2))
    ok = np.array([t.lower() in MODEL_TYPES for t in types], dtype=bool)
    mask = ok[np.asarray(attrs[0], dtype=np.int64)]
    sx, sy, ex, ey = (np.asarray(seg[i], dtype=np.float64)[mask] for i in (0, 1, 3, 4))
    return np.concatenate([np.column_stack((sx, sy)), np.column_stack((ex, ey))])


def missing_parts(pts: np.ndarray, footprints: list[list[float]], names: list[str], tol: float = TOLERANCE) -> list[str]:
    """Names of parts whose footprint (grown by `tol`) holds no model extrusion."""
    out = []
    for f, name in zip(footprints, names):
        inside = ((pts[:, 0] >= f[0] - tol) & (pts[:, 0] <= f[2] + tol) &
                  (pts[:, 1] >= f[1] - tol) & (pts[:, 1] <= f[3] + tol)) if len(pts) else np.zeros(0, bool)
        if not inside.any():
            out.append(name)
    return out


def extents_match(pts: np.ndarray, footprints: list[list[float]], tol: float = TOLERANCE) -> bool:
    """Whether the model extrusion sits where the footprints say, with room for thin tips.

    Two one-sided checks on the x/y extents: the extrusion must not reach outside the union of the
    footprints grown by `tol` (a part printed somewhere else does), and it may fall short of the union
    by at most max(3 mm, 3 % of the size) per side (a wall's centreline sits inside the mesh, and sharp
    or thin tips retreat further or do not print at all)."""
    if not len(pts) or not footprints:
        return False
    want = [min(f[0] for f in footprints), min(f[1] for f in footprints),
            max(f[2] for f in footprints), max(f[3] for f in footprints)]
    got = [pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()]
    slack = [max(3.0, 0.03 * (want[2] - want[0])), max(3.0, 0.03 * (want[3] - want[1]))]
    return (got[0] >= want[0] - tol and got[1] >= want[1] - tol and got[2] <= want[2] + tol and got[3] <= want[3] + tol
            and got[0] <= want[0] + slack[0] and got[1] <= want[1] + slack[1]
            and got[2] >= want[2] - slack[0] and got[3] >= want[3] - slack[1])


# ---------------------------------------------------------------- arrange

def _nudge(foot: list[float]) -> tuple[float, float]:
    """Shift that takes a footprint out of the no-print corner (and keeps it on the bed), else (0, 0)."""
    x0, y0, x1, y1 = NO_PRINT
    if foot[2] <= x0 or foot[0] >= x1 or foot[3] <= y0 or foot[1] >= y1:
        return (0.0, 0.0)
    left, up = foot[2] - x0 + 1.0, y1 - foot[1] + 1.0
    if left <= up and foot[0] - left >= 0:
        return (-left, 0.0)
    return (0.0, up) if foot[3] + up <= BED else (-left, 0.0)


def arrange_plate(source: Path, info: ModelInfo, plate: int, parts: list[dict], process: str | None = None,
                  timeout: int = 180, added: dict[str, AddedModel] | None = None, plan: PartPlan | None = None) -> list[dict]:
    """OrcaSlicer's own arrange on the edited plate (skipped parts removed, scale/rotation/mirror kept).
    Returns the request's parts with new transforms (4x4 row-major, G-code frame) for the included ones;
    skipped parts come back unchanged. Parts that still touch the no-print corner are nudged out of it."""
    from orcaslicer_mcp import orca
    from .slicing import MACHINE, VENDOR

    source = Path(source)
    if source.suffix.lower() not in (".3mf", ".stl"):
        raise ValueError("arrange needs a 3MF or STL model")
    parts = validate_parts(parts)
    if not any(p["include"] for p in parts):
        raise ValueError("Include at least one part")
    with tempfile.TemporaryDirectory(prefix="arrange-") as td:
        work = Path(td)
        if source.suffix.lower() == ".stl":   # the same one-object wrap that slicing an edited STL uses
            from .parts import stl_to_3mf
            from .threemf import read_3mf
            source = stl_to_3mf(source, work / "stl_wrapped.3mf")
            info = read_3mf(source)
        stripped = strip_3mf(source, work / "stripped.3mf", plan=plan)
        extracted = extract_plate(stripped, work / "plate.3mf", plate, plate_origin(source, info, plate))
        edited = work / "edited.3mf"
        apply_edits(extracted, edited, info, plate, parts, added, plan=plan)
        arranged = orca.arrange_3mf(edited, VENDOR, MACHINE, process or defaults.balanced(), work / "out", timeout=timeout)
        with zipfile.ZipFile(edited) as z:
            old_items = _scan_items(z.read(root_model_path(z)))
            ids = _ids_of(z, old_items)
        with zipfile.ZipFile(arranged) as z:
            new_items = _scan_items(z.read(root_model_path(z)))
        if len(new_items) != len(ids):
            raise ValueError("arrange returned a different number of parts")
        model = _Model(edited)
        unplaced: set[str] = set()
        try:
            by_id: dict[str, list[float]] = {}
            # OrcaSlicer renumbers (and may reorder) the objects when it saves the arranged plate, so ids cannot
            # pair them. Pair by the mesh itself (vertex count and local size); equal meshes pair in order.
            # It also re-centres each mesh on its own origin, so a part's new place is read as how far its
            # world-space centre moved, which is added to the pose the part had.
            out_model = _Model(arranged)
            try:
                def sig(mod, oid):
                    v = mod.object_mesh(oid)[0]
                    return (len(v), tuple(np.round(v.max(axis=0) - v.min(axis=0), 2)))
                pool: dict[tuple, list] = {}
                for it in new_items:
                    pool.setdefault(sig(out_model, it.oid), []).append(it)
                pairs = []
                for pid in ids:
                    key = sig(model, old_items[len(pairs)].oid)
                    if not pool.get(key):
                        raise ValueError("arrange returned different parts than it was given")
                    it = pool[key].pop(0)
                    pairs.append((pid, it, _bounds(out_model.object_mesh(it.oid)[0], it.tr)))
            finally:
                out_model.close()
            for (pid, it, nb), old in zip(pairs, old_items):
                verts = model.object_mesh(old.oid)[0]
                m = _sub(old.tr, -SHIFT[0], -SHIFT[1])   # the pose it had, G-code frame
                ob = _bounds(verts, m)
                m[9] += (nb[0] + nb[3] - ob[0] - ob[3]) / 2
                m[10] += (nb[1] + nb[4] - ob[1] - ob[4]) / 2
                b = _bounds(verts, m)
                dx, dy = _nudge([b[0], b[1], b[3], b[4]])
                m[9] += dx
                m[10] += dy
                by_id[pid] = m
                # more parts than the bed holds: Orca lays the rest out on further plates beside this one
                fb = _bounds(verts, m)
                if fb[0] < -0.5 or fb[1] < -0.5 or fb[3] > BED + 0.5 or fb[4] > BED + 0.5:
                    unplaced.add(pid)
        finally:
            model.close()
    out = []
    for p in parts:
        if p["include"] and p["id"] in unplaced:
            out.append({**p, "include": False, "unplaced": True})   # kept off the plate, pose as it was
        else:
            out.append({**p, "transform": to16(by_id[p["id"]]) if p["include"] and p["id"] in by_id else p["transform"]})
    return out
