"""Settings of single parts: what a designer's file may bring in, the user's own edits, and the names of what is left out.

Values use the app's setting ids (settings_spec); OrcaSlicer's keys exist only in `read` and `write`. A part is an OrcaSlicer
object, so copies share its settings. Inside a part (a modifier, or one of several meshes) OrcaSlicer honours only the INSIDE ids.
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET

from .designer import NOZZLE, _project, _typed, designer_overrides
from .settings_spec import BY_ID, normalize, to_orca

INSIDE = ("wall_loops", "sparse_infill_density", "sparse_infill_pattern", "top_shell_layers", "bottom_shell_layers")
SUPPORT = ("supports", "support_style", "support_coverage", "support_threshold_angle")
WHOLE = ("layer_height", "brim_type", "brim_width", "seam_position", *SUPPORT)   # one value for all of a part
IDS = (*INSIDE, *WHOLE)

_PLAIN = (*INSIDE, "layer_height", "brim_type", "brim_width", "seam_position", "support_threshold_angle")   # spelled like OrcaSlicer's
_SUPPORT_KEYS = ("enable_support", "support_type", "support_style")
ORCA_KEYS = {*_PLAIN, *_SUPPORT_KEYS}   # every key `write` can make
# object/part metadata that is geometry or assignment, not a setting
NOT_SETTINGS = {"name", "extruder", "matrix", "source_file", "source_object_id", "source_volume_id", "source_offset_x", "source_offset_y",
                "source_offset_z", "source_in_inches", "source_in_meters", "volume_type", "text_information", "modifier", "face_count"}
NOZZLE_MARK = "printhub_part_nozzle"   # project setting of files made here: the nozzle their part layer heights were checked for

SETTINGS_FILE, PRUSA_FILE = "Metadata/model_settings.config", "Metadata/Slic3r_PE_model.config"
RANGES_FILES = ("Metadata/layer_config_ranges.xml", "Metadata/Prusa_Slicer_layer_config_ranges.xml")
PROFILE_FILES = ("Metadata/layer_heights_profile.txt", "Metadata/Slic3r_PE_layer_heights_profile.txt")
GCODE_FILES = ("Metadata/custom_gcode_per_layer.xml", "Metadata/Prusa_Slicer_custom_gcode_per_print_z.xml")

_NAMES = {"enable_support": "Supports", "support_type": "Support type", "support_style": "Support style", "xy_hole_compensation": "Hole size compensation",
          "xy_contour_compensation": "Outline size compensation", "elefant_foot_compensation": "Elephant foot compensation",
          "support_critical_regions_only": "Critical supports only", "extruder": "Filament colour", "spiral_mode": "Vase mode"}


def label(key: str) -> str:
    """An OrcaSlicer key in plain words."""
    if key in _NAMES:
        return _NAMES[key]
    return BY_ID[key].label if key in BY_ID else key.replace("_", " ").strip().capitalize()


# ---------------------------------------------------------------- one part's metadata

def _one(oid: str, value) -> dict:
    try:
        return normalize({oid: value})
    except (ValueError, TypeError):
        return {}


def _support(md: dict[str, str]) -> dict:
    out: dict = {}
    if md.get("enable_support") in ("0", "1"):
        out["supports"] = md["enable_support"] == "1"
    kind, style = md.get("support_type", ""), md.get("support_style", "")
    if kind.startswith(("tree", "hybrid")) or (not kind and (style.startswith("tree") or style == "organic")):
        out["support_style"] = "trees"
    elif kind.startswith("normal") or style in ("grid", "snug"):
        out["support_style"] = "snug" if style == "snug" else "grid"
    if "manual" in kind and "support_style" in out:
        out["support_coverage"] = "painted"
    return out


def read(md: dict[str, str], nozzle: float = NOZZLE, inside: bool = False) -> tuple[dict, list[str]]:
    """(allowed values by id, keys left out) of an object's or volume's metadata."""
    out: dict = {}
    dropped: list[str] = []
    support = {} if inside else _support(md)
    for key, raw in md.items():
        if key in NOT_SETTINGS:
            continue
        if key in _SUPPORT_KEYS and not inside:
            ok = {"enable_support": "supports", "support_type": "support_style"}.get(key, key) in support or raw == "default"
        elif key not in _PLAIN or (inside and key not in INSIDE) or (key == "layer_height" and nozzle != NOZZLE):
            ok = False
        else:
            try:
                got = _one(key, float(raw) if key == "layer_height" else _typed(key, raw))
            except (ValueError, OverflowError):
                got = {}
            out.update(got)
            ok = bool(got)
        if not ok:
            dropped.append(key)
    return {**out, **support}, dropped


def write(values: dict) -> dict[str, str]:
    """OrcaSlicer metadata for values by id."""
    if values.get("support_coverage") and "support_style" not in values:
        values = {**values, "support_style": "grid"}
    out = to_orca(values, "")
    out.pop("support_critical_regions_only", None)   # a whole-plate setting
    return out


# ---------------------------------------------------------------- the user's edits

_PART_ID = re.compile(r"^(?:\d+|\+[0-9a-f]{12})$")   # an object of the plate, or a model added to it


def check_edits(raw) -> dict[str, dict]:
    """{part: {setting: value, or None for "same as plate"}} checked; parts with no change are left out."""
    if not isinstance(raw, dict):
        raise ValueError("part_settings must be an object")
    out = {}
    for pid, vals in raw.items():
        if not isinstance(pid, str) or not _PART_ID.match(pid):
            raise ValueError(f"unknown part {pid}")
        if not isinstance(vals, dict):
            raise ValueError(f"part {pid}: settings must be an object")
        for k in vals:
            if k not in IDS:
                raise ValueError(f"{label(k) if k in BY_ID else k} can't be set for a single part")
        good = normalize(vals)
        good = {k: good.get(k) for k in vals}   # None stays: it takes the designer's value away
        if good:
            out[pid] = good
    return out


def read_choice(d: dict) -> tuple[bool, dict[str, dict]]:
    """(the "Use per-part settings" switch, the edits) of a slice request or saved setup."""
    use = d.get("use_part_settings", True)
    if not isinstance(use, bool):
        raise ValueError("use_part_settings must be true or false")
    return use, check_edits(d.get("part_settings") or {})


@dataclass
class PartPlan:
    """How the parts of a file are set for one slice (or a combined/split file)."""
    use: bool = True                                       # the "Use per-part settings" switch
    edits: dict[str, dict] = field(default_factory=dict)   # see check_edits
    supports: bool = True                                  # supports are on for the plate
    marks: bool = True                                     # painted supports are kept
    skip: set[str] = field(default_factory=set)            # parts left without any

    def on(self, oid: str) -> bool:
        return self.use and oid not in self.skip

    def values(self, oid: str, theirs: dict) -> dict:
        if not self.on(oid):
            return {}
        out = {k: v for k, v in {**theirs, **self.edits.get(oid, {})}.items() if v is not None}
        if not self.supports:
            out = {k: v for k, v in out.items() if k not in SUPPORT}
        elif not self.marks:
            out.pop("support_coverage", None)   # "only where painted" without the paint would be none at all
        return out


# ---------------------------------------------------------------- whole files

def metadata(el: ET.Element) -> dict[str, str]:
    return {m.get("key"): m.get("value", "") for m in el.findall("metadata") if m.get("key")}


def part_nozzle(ps: dict) -> float:
    v = ps.get(NOZZLE_MARK) or ps.get("nozzle_diameter") or NOZZLE
    try:
        return float(v[0] if isinstance(v, list) else v)
    except (TypeError, ValueError):
        return NOZZLE


def _config(z: zipfile.ZipFile, name: str) -> ET.Element | None:
    try:
        return ET.fromstring(z.read(name))
    except (KeyError, ET.ParseError):
        return None


def is_mesh(part: ET.Element) -> bool:
    return part.get("subtype", "normal_part") == "normal_part"


def object_settings(ob: ET.Element, nozzle: float) -> tuple[dict, list[dict]]:
    """(the part's own values, its areas with values of their own) of one <object>. The only mesh's values are the part's own."""
    values, _ = read(metadata(ob), nozzle)
    meshes = [p for p in ob.findall("part") if is_mesh(p)]
    areas = []
    for p in ob.findall("part"):
        if p.get("subtype", "normal_part") not in ("normal_part", "modifier_part"):
            continue
        inner, _ = read(metadata(p), nozzle, inside=True)
        if is_mesh(p) and len(meshes) == 1:
            values.update(inner)
        elif inner:
            areas.append({"name": metadata(p).get("name") or "Area", "kind": "mesh" if is_mesh(p) else "modifier", "values": inner})
    return values, areas


def plate_part_settings(path: Path, plate: int) -> dict[str, dict]:
    """{object id: {"values", "areas"}} for the parts of a plate that have settings of their own in the file."""
    try:
        if Path(path).suffix.lower() != ".3mf":
            return {}
        with zipfile.ZipFile(path) as z:
            root = _config(z, SETTINGS_FILE)
    except (OSError, zipfile.BadZipFile):
        return {}
    if root is None:
        return {}
    nozzle, wanted, plates = part_nozzle(_project(path)), None, root.findall("plate")
    for n, pl in enumerate(plates, 1):
        if metadata(pl).get("plater_id", str(n)) == str(plate):
            wanted = {metadata(mi).get("object_id") for mi in pl.findall("model_instance")}
    out = {}
    for ob in root.findall("object"):
        if plates and ob.get("id") not in (wanted or ()):
            continue
        values, areas = object_settings(ob, nozzle)
        if values or areas:
            out[ob.get("id", "")] = {"values": values, "areas": areas}
    return out


_PAINT = {"seam": re.compile(rb'(?:paint_seam|custom_seam)="[^"]'), "fuzzy": re.compile(rb'(?:paint_fuzzy_skin|slic3rpe:fuzzy_skin)="[^"]')}


@lru_cache(maxsize=256)
def _extras(path: str, _mtime: int) -> frozenset[str]:
    found = set()
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        for what, files in (("ranges", RANGES_FILES), ("profile", PROFILE_FILES), ("gcode", GCODE_FILES)):
            for f in files:
                data = z.read(f) if f in names else b""
                if (b"<range" in data) if what == "ranges" else (b"<layer" in data or b"<code" in data) if what == "gcode" else data.strip():
                    found.add(what)
        for name in names:
            if not name.lower().endswith(".model"):
                continue
            with z.open(name) as f:
                tail = b""
                while len(found & set(_PAINT)) < len(_PAINT) and (chunk := f.read(1 << 22)):
                    found |= {k for k, rx in _PAINT.items() if rx.search(tail + chunk)}
                    tail = chunk[-40:]
    return frozenset(found)


def extras(path: Path) -> frozenset[str]:
    """What else a 3MF carries: "seam" and "fuzzy" paint, height "ranges", a variable-layer-height "profile", "gcode" at layers."""
    path = Path(path)
    if path.suffix.lower() != ".3mf":
        return frozenset()
    try:
        return _extras(str(path), path.stat().st_mtime_ns)
    except (OSError, zipfile.BadZipFile):
        return frozenset()


def _dropped_parts(root: ET.Element, nozzle: float, say) -> list[tuple[str, list[str]]]:
    out = []
    for ob in root.findall("object"):
        md = metadata(ob)
        name = md.get("name") or f"Object {ob.get('id')}"
        keys = [say(k) for k in read(md, nozzle)[1]]
        ranges = [r for r in ob.findall("layer_config_ranges")]
        out.append((name, keys + (["Height ranges"] if ranges else [])))
        for p in ob.findall("part"):
            sub, pmd = p.get("subtype", "normal_part"), metadata(p)
            keys = [say(k) for k in read(pmd, nozzle, inside=True)[1]]
            if sub == "modifier_part" and pmd.get("extruder", "0") not in ("", "0") and pmd["extruder"] != md.get("extruder", "1"):
                keys.append(label("extruder"))
            out.append((f"{name} › {pmd.get('name') or 'area'}", keys))
    return out


def dropped_settings(path: Path) -> list[dict]:
    """[{"where", "names"}]: every setting in the designer's file that is not used, in plain words."""
    path = Path(path)
    if path.suffix.lower() != ".3mf":
        return []
    ps, has, nozzle = _project(path), extras(path), part_nozzle(_project(path))
    try:
        with zipfile.ZipFile(path) as z:
            root, prusa = _config(z, SETTINGS_FILE), _config(z, PRUSA_FILE)
    except (OSError, zipfile.BadZipFile):
        return []

    def say(key: str) -> str:
        return f"{label(key)} (for a {nozzle:g} mm nozzle)" if key.endswith("layer_height") and nozzle != NOZZLE else label(key)

    taken = designer_overrides(path)
    used = {**dict.fromkeys(taken), **({"enable_support": 1} if "supports" in taken else {}),
            **({"support_type": 1} if "support_style" in taken else {}),
            **({"support_critical_regions_only": 1} if "support_coverage" in taken else {})}
    listed = ps.get("different_settings_to_system")
    listed = [[k for k in str(x).split(";") if k] for x in listed] if isinstance(listed, list) else []
    whole = [say(k) for k in (listed[0] if listed else []) if k not in used]
    if nozzle != NOZZLE and ps.get("layer_height") and say("layer_height") not in whole:
        whole.append(say("layer_height"))
    if root is not None:
        for pl in root.findall("plate"):
            md = metadata(pl)
            if "object" in md.get("print_sequence", ""):
                whole.append(label("print_sequence"))
            if md.get("spiral_mode") in ("1", "true"):
                whole.append(label("spiral_mode"))
    whole += [text for what, text in (("ranges", "Height ranges"), ("profile", "Variable layer height"), ("gcode", "Pauses and G-code at a layer"),
                                      ("fuzzy", "Painted fuzzy skin")) if what in has]
    rows = [("Whole model", whole)]
    if root is not None:
        rows += _dropped_parts(root, nozzle, say)
    elif prusa is not None:
        for ob in prusa.findall("object"):
            mds = [metadata(ob), *(metadata(v) for v in ob.findall("volume"))]
            rows.append((mds[0].get("name") or f"Object {ob.get('id')}", [label(k) for md in mds for k in md if k not in NOT_SETTINGS]))
    rows.append(("Filament and printer", [label(k) for ks in listed[1:] for k in ks]))
    merged: dict[str, list[str]] = {}
    for where, names in rows:
        merged.setdefault(where, []).extend(names)
    return [{"where": w, "names": list(dict.fromkeys(n))} for w, n in merged.items() if n]
