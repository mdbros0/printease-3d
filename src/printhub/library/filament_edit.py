"""The user's own filament profiles: small, validated edits saved as copies next to (never over) OrcaSlicer's.

A copy is a tiny JSON file in <data>/profiles/filament that `inherits` the stock profile and holds only the
edited keys, so "reset to stock" just empties it and deleting it brings back the stock profile untouched."""

from __future__ import annotations

import json
import re
from pathlib import Path

from orcaslicer_mcp import orca
from printhub import defaults

# id -> (orca key, label, unit, min, max, step, decimals, warn_above)
FIELDS: dict[str, dict] = {f["id"]: f for f in [
    dict(id="nozzle", key="nozzle_temperature", label="Nozzle temperature", unit="°C", min=170, max=300, step=5, warn=260),
    dict(id="nozzle_first", key="nozzle_temperature_initial_layer", label="First-layer nozzle", unit="°C", min=170, max=300, step=5, warn=260),
    dict(id="bed_textured", key="textured_plate_temp", label="Bed · textured plate", unit="°C", min=0, max=110, step=5),
    dict(id="bed_textured_first", key="textured_plate_temp_initial_layer", label="Bed first layer · textured", unit="°C", min=0, max=110, step=5),
    dict(id="bed_smooth", key="hot_plate_temp", label="Bed · smooth plate", unit="°C", min=0, max=110, step=5),
    dict(id="bed_smooth_first", key="hot_plate_temp_initial_layer", label="Bed first layer · smooth", unit="°C", min=0, max=110, step=5),
    dict(id="flow", key="filament_flow_ratio", label="Flow ratio", unit="", min=0.8, max=1.2, step=0.01),
    dict(id="retract_len", key="filament_retraction_length", label="Retraction length", unit="mm", min=0, max=6, step=0.1),
    dict(id="retract_speed", key="filament_retraction_speed", label="Retraction speed", unit="mm/s", min=5, max=100, step=5),
    dict(id="fan_min", key="fan_min_speed", label="Part fan min", unit="%", min=0, max=100, step=5),
    dict(id="fan_max", key="fan_max_speed", label="Part fan max", unit="%", min=0, max=100, step=5),
    dict(id="max_flow", key="filament_max_volumetric_speed", label="Max volumetric speed", unit="mm³/s", min=1, max=40, step=0.5),
    dict(id="pa", key="pressure_advance", label="Pressure advance", unit="", min=0, max=0.2, step=0.001),
]}
PA_SWITCH = "enable_pressure_advance"
_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


class FilamentError(ValueError):
    pass


class Missing(FilamentError):
    pass


class Exists(FilamentError):
    pass


def _dir(create: bool = False) -> Path:
    d = orca.user_profile_dir("filament")
    if d is None:
        import os
        env = os.environ.get("ORCA_USER_PROFILES")
        if not env:
            raise FilamentError("user profile folder is not configured")
        d = Path(env) / "filament"
        if create:
            d.mkdir(parents=True, exist_ok=True)
    return d


def _file(name: str) -> Path:
    d = _dir()
    for f in d.glob("*.json"):
        if json.loads(f.read_text(encoding="utf-8")).get("name") == name:
            return f
    raise Missing(f"no profile copy named '{name}'")


def user_names() -> frozenset[str]:
    try:
        return frozenset(json.loads(f.read_text(encoding="utf-8")).get("name") for f in _dir().glob("*.json"))
    except (FilamentError, ValueError, OSError):
        return frozenset()


def is_user(name: str) -> bool:
    try:
        _file(name)
        return True
    except (Missing, FilamentError):
        return False


def _clean_name(name: object) -> str:
    n = str(name or "").strip()
    if not n or len(n) > 80 or _BAD.search(n):
        raise FilamentError("name must be 1-80 characters without \\ / : * ? \" < > |")
    return n


def _read(name: str) -> dict:
    root = orca.profiles_root(orca.find_exe())
    return orca.resolve_profile(root, "Elegoo", "filament", name)


def _num(v) -> float | None:
    v = v[0] if isinstance(v, list) and v else v
    try:
        return float(v)
    except (TypeError, ValueError):
        return None  # missing or "nil": the printer's own value applies


def _fmt(x: float, step: float) -> str:
    if step >= 1:
        return str(int(round(x)))
    places = 3 if step < 0.01 else 2
    return f"{x:.{places}f}".rstrip("0").rstrip(".")


def values_of(flat: dict) -> dict[str, float | None]:
    return {i: _num(flat.get(f["key"])) for i, f in FIELDS.items()}


def spec() -> list[dict]:
    return [{k: f.get(k) for k in ("id", "label", "unit", "min", "max", "step", "warn")} for f in FIELDS.values()]


def validate(values: dict) -> dict[str, float]:
    out: dict[str, float] = {}
    for i, v in (values or {}).items():
        f = FIELDS.get(i)
        if f is None:
            raise FilamentError(f"unknown field '{i}'")
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise FilamentError(f"{f['label']} must be a number")
        if not f["min"] <= v <= f["max"]:
            raise FilamentError(f"{f['label']} must be between {f['min']} and {f['max']} {f['unit']}".strip())
        out[i] = float(v)
    if "fan_min" in out and "fan_max" in out and out["fan_min"] > out["fan_max"]:
        raise FilamentError("Part fan min cannot exceed max")
    return out


def _to_json(values: dict[str, float]) -> dict:
    out = {FIELDS[i]["key"]: [_fmt(v, FIELDS[i]["step"])] for i, v in values.items()}
    if "pa" in values:  # Orca only writes SET_PRESSURE_ADVANCE when it is switched on
        out[PA_SWITCH] = ["1"]
    return out


def _stock_of(name: str) -> str | None:
    try:
        return json.loads(_file(name).read_text(encoding="utf-8")).get("printhub_stock")
    except FilamentError:
        return None


def get(name: str) -> dict:
    """Editable values of any profile (stock or copy) plus its stock values for 'reset'."""
    user = is_user(name)
    stock = _stock_of(name) if user else name
    return {"name": name, "user": user, "stock": stock, "copy_name": (stock or name) + defaults.copy_suffix(), "fields": spec(),
            "values": values_of(_read(name)), "stock_values": values_of(_read(stock)) if stock else None}


def create(base: str, name: str | None, values: dict) -> dict:
    """Save a copy of `base` (a stock profile, or another copy's stock) with `values` changed."""
    stock = _stock_of(base) or base
    vals = validate(values)
    _read(stock)  # raises OrcaError if the stock profile is unknown
    name = _clean_name(name or stock + defaults.copy_suffix())
    d = _dir(create=True)
    if name in orca._index(orca.profiles_root(orca.find_exe()), "Elegoo", "filament"):
        raise Exists(f"a profile named '{name}' already exists")
    # a copy of a copy keeps the earlier edits, then applies the new ones
    base_edits = {}
    if is_user(base):
        base_edits = {k: v for k, v in json.loads(_file(base).read_text(encoding="utf-8")).items() if k in {f["key"] for f in FIELDS.values()} | {PA_SWITCH}}
    data = {"type": "filament", "name": name, "inherits": stock, "from": "User", "instantiation": "true",
            "printhub_stock": stock, **base_edits, **_to_json(vals)}
    (d / f"{re.sub(r'[^A-Za-z0-9._ -]', '_', name)}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return get(name)


def update(name: str, values: dict) -> dict:
    f = _file(name)
    data = json.loads(f.read_text(encoding="utf-8"))
    data.update(_to_json(validate(values)))
    # re-check the whole profile (fan min/max may now cross)
    merged = values_of({**_read(data["printhub_stock"]), **data})
    if None not in (merged["fan_min"], merged["fan_max"]) and merged["fan_min"] > merged["fan_max"]:
        raise FilamentError("Part fan min cannot exceed max")
    f.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return get(name)


def reset(name: str) -> dict:
    f = _file(name)
    data = json.loads(f.read_text(encoding="utf-8"))
    keep = {k: v for k, v in data.items() if k not in {x["key"] for x in FIELDS.values()} | {PA_SWITCH}}
    f.write_text(json.dumps(keep, indent=1, ensure_ascii=False), encoding="utf-8")
    return get(name)


def rename(name: str, new: str) -> dict:
    f = _file(name)
    new = _clean_name(new)
    if new != name and new in orca._index(orca.profiles_root(orca.find_exe()), "Elegoo", "filament"):
        raise Exists(f"a profile named '{new}' already exists")
    data = json.loads(f.read_text(encoding="utf-8"))
    data["name"] = new
    f.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return get(new)


def delete(name: str) -> None:
    _file(name).unlink()


def export_all() -> list[dict]:
    """The user's own copies, each as {name, stock, values} with only the edited fields (never stock profiles)."""
    by_key = {f["key"]: i for i, f in FIELDS.items()}
    out = []
    try:
        files = sorted(_dir().glob("*.json"))
    except FilamentError:
        return out
    for f in files:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        vals = {by_key[k]: float(v[0]) for k, v in d.items() if k in by_key and isinstance(v, list) and v and _num(v) is not None}
        if d.get("name") and d.get("printhub_stock"):
            out.append({"name": d["name"], "stock": d["printhub_stock"], "values": vals})
    return out


def unique_name(name: str, taken) -> str:
    """`name`, or `name (2)`, `name (3)`... when it is already taken."""
    if name not in taken:
        return name
    n = 2
    while f"{name} ({n})" in taken:
        n += 1
    return f"{name} ({n})"
