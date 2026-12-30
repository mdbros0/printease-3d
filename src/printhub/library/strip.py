"""Write a cleaned copy of a Bambu/Orca/Prusa 3MF before slicing.

All Bambu process/printer/filament settings are removed (the CC2 presets are used instead);
geometry, plates, colour assignment and the designer's support marks (painted areas, blocker and
enforcer parts; unless `keep_support_marks` is off) stay. With an `extruder_map` the file's colours are merged
onto fewer extruders (object/part `extruder` values and painted-colour codes are remapped).

Mesh entries can be tens of MB, so `.model` entries are streamed in CHUNK-sized pieces and never
read whole; entries that need no change are copied with `shutil.copyfileobj`.
"""
from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from .paint import remap_states
from .threemf import SUPPORT_SUBTYPES, root_model_path

CHUNK = 1 << 20

# Files that only carry Bambu printer/process/filament settings or a previous slice.
DROP = re.compile(
    r"^Metadata/(project_settings\.config|filament_settings_\d+\.config|slice_info\.config|"
    r"plate_\d+\.json|.*\.gcode(\.md5)?|custom_gcode_per_layer\.xml|filament_sequence\.json|"
    r"process_settings_\d+\.config|machine_settings_\d+\.config|print_profile\.config|layer_heights_profile\.txt)$", re.I)
# model_settings.config object/part metadata that is geometry/assignment, not a setting.
KEEP_KEYS = {"name", "extruder", "matrix", "source_file", "source_object_id", "source_volume_id",
             "source_offset_x", "source_offset_y", "source_offset_z", "plater_id", "plater_name",
             "locked", "thumbnail_file", "thumbnail_no_light_file", "top_file", "pick_file",
             "object_id", "instance_id", "identify_id"}
PLATE_KEYS = {"plater_id", "plater_name", "locked", "thumbnail_file", "thumbnail_no_light_file",
              "top_file", "pick_file"}
REMOVED_SUBTYPES = {"modifier_part"}

_TRIANGLE = re.compile(rb"<triangle\b[^>]*>")
_DROP_ATTR = re.compile(rb'\spaint_seam="[^"]*"')
_DROP_MARKS = re.compile(rb'\s(?:paint_supports|paint_seam|slic3rpe:custom_supports)="[^"]*"')
_PAINT_ATTR = re.compile(rb'(\s(?:paint_color|slic3rpe:mmu_segmentation)=")([^"]*)(")')
_COMPONENT = re.compile(rb"<component\b[^>]*>")
_COMP_ID = re.compile(rb'\bobjectid="(\d+)"')
# The CLI refuses files from a newer slicer ("File Version 2.7.1.57 not supported by current cli
# version"); the stamp only names the app that saved it.
_STAMP = re.compile(rb'(<metadata name="Application">)BambuStudio[^<]*')


def _strip_model_settings(xml: bytes, extruder_map: dict[int, int] | None, gone: set[str]) -> tuple[bytes, set[int]]:
    """Trim settings from model_settings.config. Returns (new xml, ids of removed parts)."""
    root = ET.fromstring(xml)
    removed: set[int] = set()
    for ob in root.findall("object"):
        for part in list(ob.findall("part")):
            if part.get("subtype") in gone:
                if (pid := part.get("id")) and pid.isdigit():
                    removed.add(int(pid))
                ob.remove(part)
        for el in [ob, *ob.findall("part")]:
            for m in list(el.findall("metadata")):
                if m.get("key") is None:
                    continue                      # e.g. <metadata face_count="..."/>: mesh info, not a setting
                if m.get("key") not in KEEP_KEYS:
                    el.remove(m)
                elif m.get("key") == "extruder" and extruder_map and (m.get("value") or "").isdigit():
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


_PRUSA_EXTRUDER = re.compile(rb'(<metadata\s+type="(?:object|volume)"\s+key="extruder"\s+value=")(\d+)(")')


def _remap_prusa_config(xml: bytes, extruder_map: dict[int, int]) -> bytes:
    """Slic3r_PE_model.config object/volume extruders (0 = inherit stays 0 unless mapped)."""
    return _PRUSA_EXTRUDER.sub(
        lambda m: m.group(1) + str(extruder_map.get(int(m.group(2)), int(m.group(2)))).encode() + m.group(3), xml)


def _fix_triangle(tag: bytes, extruder_map: dict[int, int] | None, drop: re.Pattern) -> bytes:
    tag = drop.sub(b"", tag)
    if extruder_map:
        tag = _PAINT_ATTR.sub(
            lambda m: m.group(1) + remap_states(m.group(2).decode("ascii"), extruder_map).encode("ascii") + m.group(3), tag)
    return tag


def _fix_piece(piece: bytes, extruder_map: dict[int, int] | None, is_root: bool, removed: set[int], drop: re.Pattern) -> bytes:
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


def strip_3mf(src: Path, dst: Path, extruder_map: dict[int, int] | None = None, keep_support_marks: bool = True) -> Path:
    gone = REMOVED_SUBTYPES if keep_support_marks else REMOVED_SUBTYPES | SUPPORT_SUBTYPES
    drop = _DROP_ATTR if keep_support_marks else _DROP_MARKS
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zo:
        root_path = root_model_path(zi)
        removed: set[int] = set()
        settings: bytes | None = None
        if "Metadata/model_settings.config" in zi.namelist():
            settings, removed = _strip_model_settings(zi.read("Metadata/model_settings.config"), extruder_map, gone)
        for info in zi.infolist():
            name = info.filename
            if info.is_dir() or DROP.match(name):
                continue
            if name == "Metadata/model_settings.config" and settings is not None:
                zo.writestr(info.filename, settings, zipfile.ZIP_DEFLATED)
            elif name == "Metadata/Slic3r_PE_model.config" and extruder_map:
                zo.writestr(name, _remap_prusa_config(zi.read(name), extruder_map), zipfile.ZIP_DEFLATED)
            elif name.lower().endswith(".model"):
                _stream_model(zi, info, zo, extruder_map, name == root_path, removed, drop)
            else:
                out_info = zipfile.ZipInfo(name, info.date_time)
                out_info.compress_type = zipfile.ZIP_DEFLATED
                with zi.open(info) as f, zo.open(out_info, "w", force_zip64=True) as w:
                    shutil.copyfileobj(f, w, CHUNK)
    return dst
