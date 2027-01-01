"""Write a cleaned copy of a Bambu/Orca/Prusa 3MF before slicing.

All Bambu process/printer/filament settings are removed (the CC2 presets are used instead);
geometry, plates, colour assignment, painted seams and the designer's support marks (painted areas, blocker and
enforcer parts; unless `keep_support_marks` is off) stay. Of the settings on single parts and modifiers only the
allowed ones stay (part_settings.py), with the user's own edits on top. With an `extruder_map` the file's colours are merged
onto fewer extruders (object/part `extruder` values and painted-colour codes are remapped).

Mesh entries can be tens of MB, so `.model` entries are streamed in CHUNK-sized pieces and never
read whole; entries that need no change are copied with `shutil.copyfileobj`.
"""
from __future__ import annotations

import re
import shutil
import zipfile
from dataclasses import replace
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import unescape

from .designer import _project
from .paint import remap_states
from .part_settings import INSIDE, NOT_SETTINGS, PartPlan, is_mesh, metadata, part_nozzle, read, write
from .threemf import SUPPORT_SUBTYPES, root_model_path

CHUNK = 1 << 20

# Files that only carry Bambu printer/process/filament settings or a previous slice.
DROP = re.compile(
    r"^Metadata/(project_settings\.config|filament_settings_\d+\.config|slice_info\.config|"
    r"plate_\d+\.json|.*\.gcode(\.md5)?|custom_gcode_per_layer\.xml|filament_sequence\.json|"
    r"process_settings_\d+\.config|machine_settings_\d+\.config|print_profile\.config|layer_heights_profile\.txt|"
    r"layer_config_ranges\.xml|Prusa_Slicer_layer_config_ranges\.xml|Prusa_Slicer_custom_gcode_per_print_z\.xml|"
    r"Slic3r_PE_layer_heights_profile\.txt)$", re.I)
# model_settings.config object/part metadata that is geometry/assignment, not a setting.
KEEP_KEYS = {"name", "extruder", "matrix", "source_file", "source_object_id", "source_volume_id",
             "source_offset_x", "source_offset_y", "source_offset_z", "plater_id", "plater_name",
             "locked", "thumbnail_file", "thumbnail_no_light_file", "top_file", "pick_file",
             "object_id", "instance_id", "identify_id"}
PLATE_KEYS = {"plater_id", "plater_name", "locked", "thumbnail_file", "thumbnail_no_light_file",
              "top_file", "pick_file"}

_TRIANGLE = re.compile(rb"<triangle\b[^>]*>")
_DROP_ATTR = re.compile(rb'\s(?:paint_fuzzy_skin|slic3rpe:fuzzy_skin)="[^"]*"')
_DROP_MARKS = re.compile(rb'\s(?:paint_fuzzy_skin|slic3rpe:fuzzy_skin|paint_supports|slic3rpe:custom_supports)="[^"]*"')
_PAINT_ATTR = re.compile(rb'(\s(?:paint_color|slic3rpe:mmu_segmentation)=")([^"]*)(")')
_COMPONENT = re.compile(rb"<component\b[^>]*>")
_COMP_ID = re.compile(rb'\bobjectid="(\d+)"')
# The CLI refuses files from a newer slicer ("File Version 2.7.1.57 not supported by current cli
# version"); the stamp only names the app that saved it.
_STAMP = re.compile(rb'(<metadata name="Application">)BambuStudio[^<]*')


def _set_values(el: ET.Element, values: dict) -> None:
    """Leave only names and assignment in an object's or part's metadata, plus `values` (setting ids)."""
    for m in list(el.findall("metadata")):
        if m.get("key") is not None and m.get("key") not in KEEP_KEYS:   # (<metadata face_count="..."/> is mesh info, not a setting)
            el.remove(m)
    at = len(el.findall("metadata"))
    for k, v in write(values).items():
        m = ET.Element("metadata", key=k, value=v)
        el.insert(at, m)
        at += 1


def _strip_parts(ob: ET.Element, plan: PartPlan, nozzle: float, gone: set[str]) -> set[int]:
    """Set the allowed values on one object and what is inside it. Returns the ids of the parts removed."""
    oid, removed = ob.get("id", ""), set()
    edits = plan.edits.get(oid, {})
    _set_values(ob, plan.values(oid, read(metadata(ob), nozzle)[0]))
    for part in list(ob.findall("part")):
        inner = read(metadata(part), nozzle, inside=True)[0] if plan.on(oid) else {}
        if is_mesh(part):   # an edit of the part counts for its meshes too; modifiers keep their own
            inner = {k: v for k, v in inner.items() if k not in edits or k not in INSIDE}
        modifier = part.get("subtype") == "modifier_part"
        if part.get("subtype") in gone or (modifier and not inner):
            if (pid := part.get("id")) and pid.isdigit():
                removed.add(int(pid))
            ob.remove(part)
            continue
        _set_values(part, inner if modifier or is_mesh(part) else {})
        if modifier:   # prints in the part's colour: nobody picked a slot for another one
            for m in part.findall("metadata"):
                if m.get("key") == "extruder":
                    part.remove(m)
    return removed


def _new_model_settings(root_model: bytes, plan: PartPlan) -> bytes | None:
    """model_settings.config for a file without one (a plain or PrusaSlicer 3MF), when a part of it has edits."""
    conf = ET.Element("config")
    for oid in plan.edits if plan.use else ():
        values = plan.values(oid, {})
        tag = re.search(rb'<object\b[^>]*?\sid="' + oid.encode() + rb'"[^>]*>', root_model) if oid.isdigit() else None
        if tag and values:
            name = re.search(rb'\sname="([^"]*)"', tag.group(0))
            ob = ET.SubElement(conf, "object", id=oid)
            ET.SubElement(ob, "metadata", key="name", value=unescape(name.group(1).decode("utf-8", "replace"), {"&quot;": '"'}) if name else f"Object {oid}")
            _set_values(ob, values)
    return ET.tostring(conf, encoding="utf-8", xml_declaration=True) if len(conf) else None


def _strip_model_settings(xml: bytes, extruder_map: dict[int, int] | None, gone: set[str], plan: PartPlan, nozzle: float) -> tuple[bytes, set[int]]:
    """Trim settings from model_settings.config. Returns (new xml, ids of removed parts)."""
    root = ET.fromstring(xml)
    removed: set[int] = set()
    for ob in root.findall("object"):
        removed |= _strip_parts(ob, plan, nozzle, gone)
        for el in [ob, *ob.findall("part")]:
            for m in el.findall("metadata"):
                if m.get("key") == "extruder" and extruder_map and (m.get("value") or "").isdigit():
                    m.set("value", str(extruder_map.get(int(m.get("value")), int(m.get("value")))))
            for lcr in list(el.findall("layer_config_ranges")):
                el.remove(lcr)
    for lcr in list(root.findall("layer_config_ranges")):
        root.remove(lcr)
    for pl in root.findall("plate"):
        for m in list(pl.findall("metadata")):
            if m.get("key") not in PLATE_KEYS:
                pl.remove(m)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True), removed


def clean_settings(source: Path, plan: PartPlan) -> ET.Element | None:
    """The object and part settings `strip_3mf` would write for `source` (None when it would write none)."""
    with zipfile.ZipFile(source) as z:
        if "Metadata/model_settings.config" in z.namelist():
            xml, _ = _strip_model_settings(z.read("Metadata/model_settings.config"), None, set(), plan, part_nozzle(_project(source)))
        else:
            xml = _new_model_settings(z.read(root_model_path(z)), plan) if plan.use and plan.edits else None
    return ET.fromstring(xml) if xml else None


_PRUSA_EXTRUDER = re.compile(rb'(<metadata\s+type="(?:object|volume)"\s+key="extruder"\s+value=")(\d+)(")')


_PRUSA_SETTING = re.compile(rb'\s*<metadata\b[^>]*?\bkey="([^"]*)"[^>]*?/>')


def _strip_prusa_config(xml: bytes, extruder_map: dict[int, int] | None) -> bytes:
    """Slic3r_PE_model.config without object/volume settings, extruders mapped (0 = inherit stays 0 unless mapped)."""
    xml = _PRUSA_SETTING.sub(lambda m: m.group(0) if m.group(1).decode("utf-8", "replace") in NOT_SETTINGS else b"", xml)
    if not extruder_map:
        return xml
    return _PRUSA_EXTRUDER.sub(
        lambda m: m.group(1) + str(extruder_map.get(int(m.group(2)), int(m.group(2)))).encode() + m.group(3), xml)


def _fix_triangle(tag: bytes, extruder_map: dict[int, int] | None, drop: re.Pattern) -> bytes:
    tag = drop.sub(b"", tag)
    if extruder_map:
        tag = _PAINT_ATTR.sub(
            lambda m: m.group(1) + remap_states(m.group(2).decode("ascii"), extruder_map).encode("ascii") + m.group(3), tag)
    return tag


def _fix_piece(piece: bytes, extruder_map: dict[int, int] | None, is_root: bool, removed: set[int], drop: re.Pattern) -> bytes:
    if drop.search(piece) or (extruder_map and _PAINT_ATTR.search(piece)):   # most files have nothing to change in millions of triangles
        piece = _TRIANGLE.sub(lambda m: _fix_triangle(m.group(0), extruder_map, drop), piece)
    if is_root:
        piece = _STAMP.sub(rb"\1BambuStudio-02.00.00.00", piece)
        if removed:
            piece = _COMPONENT.sub(
                lambda m: b"" if (i := _COMP_ID.search(m.group(0))) and int(i.group(1)) in removed else m.group(0), piece)
    return piece


def _stream_model(zi: zipfile.ZipFile, info: zipfile.ZipInfo, zo: zipfile.ZipFile,
                  extruder_map: dict[int, int] | None, is_root: bool, removed: set[int], drop: re.Pattern) -> None:
    """Rewrite a .model entry piece by piece. Each piece ends before the last `<` seen, so it holds
    only complete tags and text; the unfinished tail is carried into the next chunk."""
    out_info = zipfile.ZipInfo(info.filename, info.date_time)
    out_info.compress_type = zipfile.ZIP_DEFLATED
    out_info.external_attr = info.external_attr
    carry = b""
    with zi.open(info) as f, zo.open(out_info, "w", force_zip64=True) as w:
        while chunk := f.read(CHUNK):
            buf = carry + chunk
            cut = buf.rfind(b"<")
            if cut <= 0:
                carry = buf
                continue
            w.write(_fix_piece(buf[:cut], extruder_map, is_root, removed, drop))
            carry = buf[cut:]
        if carry:
            w.write(_fix_piece(carry, extruder_map, is_root, removed, drop))


def strip_3mf(src: Path, dst: Path, extruder_map: dict[int, int] | None = None, keep_support_marks: bool = True,
              plan: PartPlan | None = None) -> Path:
    """`plan`: what to do with the settings of single parts (default: keep the allowed ones as they are in the file)."""
    gone = set() if keep_support_marks else SUPPORT_SUBTYPES
    plan = replace(plan or PartPlan(), marks=keep_support_marks)
    nozzle = part_nozzle(_project(src))
    drop = _DROP_ATTR if keep_support_marks else _DROP_MARKS
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zo:
        root_path = root_model_path(zi)
        removed: set[int] = set()
        settings: bytes | None = None
        if "Metadata/model_settings.config" in zi.namelist():
            settings, removed = _strip_model_settings(zi.read("Metadata/model_settings.config"), extruder_map, gone, plan, nozzle)
        elif plan.use and plan.edits and (new := _new_model_settings(zi.read(root_path), plan)):
            zo.writestr("Metadata/model_settings.config", new, zipfile.ZIP_DEFLATED)
        for info in zi.infolist():
            name = info.filename
            if info.is_dir() or DROP.match(name):
                continue
            if name == "Metadata/model_settings.config" and settings is not None:
                zo.writestr(info.filename, settings, zipfile.ZIP_DEFLATED)
            elif name == "Metadata/Slic3r_PE_model.config":
                zo.writestr(name, _strip_prusa_config(zi.read(name), extruder_map), zipfile.ZIP_DEFLATED)
            elif name.lower().endswith(".model"):
                _stream_model(zi, info, zo, extruder_map, name == root_path, removed, drop)
            else:
                out_info = zipfile.ZipInfo(name, info.date_time)
                out_info.compress_type = zipfile.ZIP_DEFLATED
                with zi.open(info) as f, zo.open(out_info, "w", force_zip64=True) as w:
                    shutil.copyfileobj(f, w, CHUNK)
    return dst
