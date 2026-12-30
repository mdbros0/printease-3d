"""Print settings from a G-code's OrcaSlicer config block (`; key = value` lines between
`; CONFIG_BLOCK_START` and `; CONFIG_BLOCK_END`, written at the END of the file)."""

from __future__ import annotations

import re

SETTINGS_KEYS = ("print_settings_id", "layer_height", "wall_loops", "sparse_infill_density",
                 "sparse_infill_pattern", "enable_support", "support_type", "brim_type",
                 "nozzle_temperature", "curr_bed_type", "bed_temperature", "filament_settings_id")
# curr_bed_type -> the per-plate bed temperature key
BED_TEMP_KEY = {"Textured PEI Plate": "textured_plate_temp", "Cool Plate": "cool_plate_temp",
                "Engineering Plate": "eng_plate_temp", "High Temp Plate": "hot_plate_temp",
                "Smooth PEI Plate": "hot_plate_temp"}
_LINE = re.compile(r"^; ([a-z0-9_]+) = (.*)$", re.M)
_START, _END = "; CONFIG_BLOCK_START", "; CONFIG_BLOCK_END"


def _first(value: str) -> str:
    """First item of a per-filament list: `220,220` -> 220, `"A";"B"` -> A."""
    value = value.strip()
    if value.startswith('"'):
        return value.split(";")[0].strip().strip('"')
    return value.split(",")[0].strip()


def parse_settings(text: str) -> dict[str, str]:
    start = text.rfind(_START)
    if start < 0:
        return {}
    end = text.find(_END, start)
    block = text[start:end if end >= 0 else len(text)]
    raw = {k: v for k, v in _LINE.findall(block)}
    out = {k: _first(raw[k]) for k in SETTINGS_KEYS if k in raw}
    bed_key = BED_TEMP_KEY.get(out.get("curr_bed_type", ""))
    if bed_key and bed_key in raw:
        out["bed_temperature"] = _first(raw[bed_key])
    return out
