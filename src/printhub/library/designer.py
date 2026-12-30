"""The settings a 3MF's designer chose for the model, as PrintEase 3D overrides.

Only choices about the model (strength, supports, surfaces, brim, layer height) are taken. Speeds,
temperatures and G-code stay with our presets: those in the file are for the designer's printer.
Bambu/Orca projects list what the designer changed (`different_settings_to_system`); anything
else in the file is their printer's stock value and is left alone.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from .settings_spec import normalize
from .threemf import read_support_marks

NOZZLE = 0.4
# override ids that are spelled like the file's key
_SAME = ("wall_loops", "sparse_infill_density", "sparse_infill_pattern", "top_shell_layers", "bottom_shell_layers",
         "ironing_type", "top_surface_pattern", "seam_position", "brim_type", "brim_width", "skirt_loops",
         "wall_generator", "initial_layer_print_height")
_SUPPORT = ("support_threshold_angle", "support_top_z_distance", "support_on_build_plate_only",
            "support_interface_top_layers", "support_interface_spacing", "support_object_xy_distance",
            "bridge_no_support")
_INT = {"wall_loops", "sparse_infill_density", "top_shell_layers", "bottom_shell_layers", "skirt_loops",
        "support_threshold_angle", "support_interface_top_layers"}
_FLOAT = {"initial_layer_print_height", "brim_width", "support_top_z_distance", "support_interface_spacing",
          "support_object_xy_distance"}
_BOOL = {"support_on_build_plate_only", "bridge_no_support"}
_BASICS = ("wall_loops", "sparse_infill_density", "sparse_infill_pattern", "enable_support")  # no change list
_SPELLING = {"zig-zag": "zigzag"}


def _project(path: Path) -> dict:
    try:
        with zipfile.ZipFile(path) as z:
            data = json.loads(z.read("Metadata/project_settings.config"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return {}
    return data if isinstance(data, dict) else {}


def _one(ps: dict, key: str) -> str:
    v = ps.get(key)
    if isinstance(v, list):
        v = v[0] if v else None
    return "" if v is None else str(v).strip()


def _typed(key: str, raw: str):
    if key in _INT:
        return int(float(raw.rstrip("%")))
    if key in _FLOAT:
        return float(raw)
    if key in _BOOL:
        return raw == "1"
    return _SPELLING.get(raw, raw)


def designer_overrides(path: Path) -> dict[str, object]:
    ps = _project(path)
    if not ps:
        return {}
    listed = ps.get("different_settings_to_system")
    changed = set(str(listed[0]).split(";")) if isinstance(listed, list) and listed else set(_BASICS)
    found: dict[str, object] = {}

    def take(oid: str, value) -> None:
        try:  # one bad value must not lose the rest
            found.update(normalize({oid: value}))
        except (ValueError, TypeError):
            pass

    try:  # the layer height is the designer's choice even when it is their preset's own value
        if float(_one(ps, "nozzle_diameter") or NOZZLE) == NOZZLE:
            take("layer_height", float(_one(ps, "layer_height")))
        else:
            changed.discard("initial_layer_print_height")
    except ValueError:
        pass

    for key in _SAME:
        if key in changed and _one(ps, key):
            try:
                take(key, _typed(key, _one(ps, key)))
            except ValueError:
                pass

    kind = _one(ps, "support_type")
    if "enable_support" in changed and _one(ps, "enable_support") == "0":
        take("supports", False)
    # "(manual)" means supports only where the designer painted them; a file with nothing painted then has none
    manual = "manual" in kind
    if _one(ps, "enable_support") == "1" and (not manual or any(read_support_marks(path).values())):
        if changed & {"enable_support", "support_type", "support_style"}:
            take("supports", True)
            style = _one(ps, "support_style")
            if kind.startswith("tree"):
                take("support_style", "trees")
            elif kind:
                take("support_style", "snug" if style == "snug" else "grid")
        if manual and "supports" in found:
            take("support_coverage", "painted")
        elif "support_critical_regions_only" in changed:
            take("support_coverage", "critical" if _one(ps, "support_critical_regions_only") == "1" else "auto")
        for key in _SUPPORT:
            if key in changed and _one(ps, key):
                try:
                    take(key, _typed(key, _one(ps, key)))
                except ValueError:
                    pass
    return found
