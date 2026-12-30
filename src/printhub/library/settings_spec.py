"""One settings list: drives override validation, OrcaSlicer keys and the app's Advanced screen.

Override ids are the keys of `SliceRequest.overrides`. `normalize` validates (and maps the old
phone keys), `to_orca` writes the OrcaSlicer process keys, `preset_values` is what a preset has.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

from orcaslicer_mcp import orca

VENDOR = "Elegoo"
GROUPS: list[tuple[str, str]] = [("quality", "Quality"), ("strength", "Strength"), ("surfaces", "Surfaces"),
                                 ("support", "Support"), ("adhesion", "Adhesion"), ("speed", "Speed"),
                                 ("advanced", "Advanced")]

# Speeds that `speed_pct` scales (mm/s in the preset).
SPEED_KEYS = ("outer_wall_speed", "inner_wall_speed", "sparse_infill_speed", "internal_solid_infill_speed",
              "top_surface_speed", "gap_infill_speed")


@dataclass
class Setting:
    id: str
    group: str
    label: str
    kind: Literal["stepper", "choice", "toggle"]
    unit: str = ""
    min: float | None = None
    max: float | None = None
    step: float | None = None
    choices: list[tuple[str, str]] = field(default_factory=list)  # (value, label) offered in the UI
    orca: dict = field(default_factory=dict)  # {"key": <orca key>, "fmt": ...} or {"virtual": <how>}
    help: str = ""  # small text under the label


def _c(*pairs: str) -> list[tuple[str, str]]:
    """'value=Label' strings (or bare values, labelled with the value) -> choices."""
    return [tuple(p.split("=", 1)) if "=" in p else (p, p) for p in pairs]  # type: ignore[misc]


# Every value Orca 2.5 accepts for the choice settings (spec 5.2a "Valid setting values").
_VALID: dict[str, tuple[str, ...]] = {
    "sparse_infill_pattern": ("concentric", "rectilinear", "alignedrectilinear", "zigzag", "grid", "triangles",
                              "tri-hexagon", "cubic", "adaptivecubic", "quartercubic", "supportcubic",
                              "lightning", "honeycomb", "3dhoneycomb", "lateral-honeycomb", "lateral-lattice",
                              "crosshatch", "tpmsd", "tpmsfk", "gyroid"),
    "top_surface_pattern": ("monotonic", "monotonicline", "rectilinear", "alignedrectilinear", "concentric",
                            "hilbertcurve", "archimedeanchords", "octagramspiral"),
    "ironing_type": ("no ironing", "top", "topmost", "solid"),
    "print_sequence": ("by layer", "by object"),
    "seam_position": ("nearest", "aligned", "aligned_back", "back", "random"),
    "brim_type": ("no_brim", "outer_only", "inner_only", "outer_and_inner", "auto_brim", "brim_ears"),
    "wall_generator": ("classic", "arachne"),
    "support_style": ("grid", "snug", "trees"),
    "support_coverage": ("auto", "critical", "painted"),
    "support_material": ("model", "1", "2", "3", "4"),
}

SPEC: list[Setting] = [
    Setting("layer_height", "quality", "Layer height", "stepper", "mm", 0.08, 0.32, 0.04, orca={"key": "layer_height", "fmt": "g"}),
    Setting("print_sequence", "quality", "Print order", "choice",
            choices=_c("by layer=By layer", "by object=By object"), orca={"key": "print_sequence"}),
    Setting("initial_layer_print_height", "quality", "First layer height", "stepper", "mm", 0.08, 0.40, 0.04,
            orca={"key": "initial_layer_print_height", "fmt": "g"}),
    Setting("wall_loops", "strength", "Walls", "stepper", "", 1, 10, 1, orca={"key": "wall_loops", "fmt": "int"}),
    Setting("sparse_infill_density", "strength", "Infill", "stepper", "%", 0, 100, 5,
            orca={"key": "sparse_infill_density", "fmt": "pct"}),
    Setting("sparse_infill_pattern", "strength", "Infill pattern", "choice",
            choices=_c("grid=Grid", "gyroid=Gyroid", "cubic=Cubic", "adaptivecubic=Adaptive cubic",
                       "lightning=Lightning", "honeycomb=Honeycomb", "rectilinear=Lines", "zigzag=Zigzag",
                       "crosshatch=Crosshatch"), orca={"key": "sparse_infill_pattern"}),
    Setting("infill_combination", "strength", "Combine infill layers", "toggle",
            orca={"key": "infill_combination", "fmt": "bool"},
            help="Faster on big parts with low infill. Not for tiny or dense parts."),
    Setting("top_shell_layers", "strength", "Top layers", "stepper", "", 0, 20, 1, orca={"key": "top_shell_layers", "fmt": "int"}),
    Setting("bottom_shell_layers", "strength", "Bottom layers", "stepper", "", 0, 20, 1,
            orca={"key": "bottom_shell_layers", "fmt": "int"}),
    Setting("ironing_type", "surfaces", "Ironing", "choice",
            choices=_c("no ironing=Off", "topmost=Topmost layer", "top=All top layers", "solid=All solid layers"),
            orca={"key": "ironing_type"}),
    Setting("top_surface_pattern", "surfaces", "Top surface pattern", "choice",
            choices=_c("monotonic=Monotonic", "monotonicline=Monotonic lines", "rectilinear=Lines",
                       "alignedrectilinear=Aligned lines", "concentric=Concentric", "hilbertcurve=Hilbert curve",
                       "archimedeanchords=Archimedean chords", "octagramspiral=Octagram spiral"),
            orca={"key": "top_surface_pattern"}),
    Setting("seam_position", "surfaces", "Seam", "choice",
            choices=_c("aligned=Aligned", "aligned_back=Aligned, rear", "back=Rear", "nearest=Nearest",
                       "random=Random"), orca={"key": "seam_position"}),
    Setting("supports", "support", "Supports", "toggle", orca={"virtual": "supports"}),
    # "critical" = only sharp tips and cantilevers; Orca honours it for tree supports only
    # "painted" = only where the designer painted supports or placed enforcers
    Setting("support_coverage", "support", "Support areas", "choice",
            choices=_c("auto=Auto", "critical=Critical only", "painted=Painted only"), orca={"virtual": "support_coverage"}),
    Setting("support_style", "support", "Support style", "choice",
            choices=_c("grid=Grid", "snug=Snug", "trees=Trees"), orca={"virtual": "support_style"}),
    Setting("support_material", "support", "Support material", "choice",
            choices=_c("model=Same as model", "1=Slot 1", "2=Slot 2", "3=Slot 3", "4=Slot 4"),
            orca={"virtual": "support_material"}),
    Setting("support_threshold_angle", "support", "Threshold angle", "stepper", "°", 10, 80, 5,
            orca={"key": "support_threshold_angle", "fmt": "int"}),
    Setting("support_top_z_distance", "support", "Top Z distance", "stepper", "mm", 0.08, 0.40, 0.04,
            orca={"key": "support_top_z_distance", "fmt": "g"}),
    Setting("support_on_build_plate_only", "support", "On build plate only", "toggle",
            orca={"key": "support_on_build_plate_only", "fmt": "bool"}),
    Setting("support_interface_top_layers", "support", "Interface layers", "stepper", "", 0, 5, 1,
            orca={"key": "support_interface_top_layers", "fmt": "int"}),
    Setting("support_interface_spacing", "support", "Interface gap", "stepper", "mm", 0, 1, 0.1,
            orca={"key": "support_interface_spacing", "fmt": "g"}),
    Setting("support_object_xy_distance", "support", "Side gap", "stepper", "mm", 0.1, 1, 0.05,
            orca={"key": "support_object_xy_distance", "fmt": "g"}),
    Setting("bridge_no_support", "support", "Skip bridges", "toggle", orca={"key": "bridge_no_support", "fmt": "bool"}),
    Setting("brim_type", "adhesion", "Brim", "choice",
            choices=_c("no_brim=Off", "auto_brim=Auto", "outer_only=Outer only"), orca={"key": "brim_type"}),
    Setting("brim_width", "adhesion", "Brim width", "stepper", "mm", 0, 20, 1, orca={"key": "brim_width", "fmt": "g"}),
    Setting("skirt_loops", "adhesion", "Skirt loops", "stepper", "", 0, 10, 1, orca={"key": "skirt_loops", "fmt": "int"}),
    Setting("speed_pct", "speed", "Print speed", "stepper", "%", 50, 150, 5, orca={"virtual": "speed_pct"}),
    # multicolour only; the printer still flushes out the back when it is off
    Setting("enable_prime_tower", "advanced", "Prime tower", "toggle", orca={"key": "enable_prime_tower", "fmt": "bool"}),
    Setting("wall_generator", "advanced", "Wall generator", "choice",
            choices=_c("classic=Classic", "arachne=Arachne"), orca={"key": "wall_generator"}),
    Setting("reduce_infill_retraction", "advanced", "Skip retraction inside infill", "toggle",
            orca={"key": "reduce_infill_retraction", "fmt": "bool"},
            help="Faster. Ooze stays hidden inside. Best with Gyroid or Crosshatch, not Grid."),
    Setting("reduce_crossing_wall", "advanced", "Avoid crossing walls", "toggle",
            orca={"key": "reduce_crossing_wall", "fmt": "bool"},
            help="Cleaner outside faces and channels. Off is faster but can leave strings."),
]
BY_ID = {s.id: s for s in SPEC}

# Value used when a preset does not define the key.
_FALLBACK = {"layer_height": 0.2, "initial_layer_print_height": 0.2, "wall_loops": 3, "sparse_infill_density": 15,
             "sparse_infill_pattern": "grid", "top_shell_layers": 5, "bottom_shell_layers": 4,
             "ironing_type": "no ironing", "top_surface_pattern": "monotonicline", "seam_position": "aligned",
             "support_threshold_angle": 30, "support_top_z_distance": 0.2, "support_on_build_plate_only": False,
             "support_interface_top_layers": 2, "support_interface_spacing": 0.5, "support_object_xy_distance": 0.35,
             "bridge_no_support": False,
             "brim_type": "auto_brim", "brim_width": 5, "skirt_loops": 0, "wall_generator": "classic",
             "enable_prime_tower": True, "print_sequence": "by layer",
             "reduce_infill_retraction": False, "infill_combination": False, "reduce_crossing_wall": False}



def _check(s: Setting, v):
    """Validate one value; returns it in its canonical type."""
    if s.kind == "toggle":
        if not isinstance(v, bool):
            raise ValueError(f"{s.label} must be on or off")
        return v
    if s.kind == "choice":
        if s.id == "support_material" and isinstance(v, int) and not isinstance(v, bool):
            v = str(v)
        if not isinstance(v, str) or v not in _VALID[s.id]:
            raise ValueError(f"{s.label} must be one of {', '.join(_VALID[s.id])}")
        return v
    whole = s.id not in ("layer_height", "initial_layer_print_height", "support_top_z_distance", "brim_width",
                         "support_interface_spacing", "support_object_xy_distance")
    if isinstance(v, bool) or not isinstance(v, int if whole else (int, float)):
        raise ValueError(f"{s.label} must be {'a whole number' if whole else 'a number'}")
    if not s.min <= v <= s.max:  # type: ignore[operator]
        raise ValueError(f"{s.label} must be {s.min:g}-{s.max:g}")
    return v


def normalize(raw: dict) -> dict[str, object]:
    """Old keys mapped onto the spec's ids; every key and value validated. None values are dropped."""
    if not isinstance(raw, dict):
        raise ValueError("overrides must be an object")
    raw = {k: v for k, v in raw.items() if v is not None}
    out: dict[str, object] = {}
    legacy: dict[str, object] = {}
    for k, v in raw.items():
        if k == "infill_pct":
            legacy["sparse_infill_density"] = v
        elif k == "walls":
            legacy["wall_loops"] = v
        elif k == "supports" and isinstance(v, str):
            if v not in ("off", "normal", "tree"):
                raise ValueError("Supports must be one of off, normal, tree")
            legacy["supports"] = v != "off"
            if v != "off":
                legacy["support_style"] = "grid" if v == "normal" else "trees"
        elif k == "brim":
            if not isinstance(v, bool):
                raise ValueError("Brim must be true or false")
            legacy["brim_type"] = "auto_brim" if v else "no_brim"
        elif k in BY_ID:
            out[k] = _check(BY_ID[k], v)
        else:
            raise ValueError(f"unknown override {k}")
    for k, v in legacy.items():
        if k not in out:  # an explicit new key wins over its old spelling
            out[k] = _check(BY_ID[k], v)
    return out


def _fmt(s: Setting, v) -> str:
    f = s.orca.get("fmt")
    if f == "g":
        return f"{v:g}"
    if f == "int":
        return str(int(v))
    if f == "pct":
        return f"{int(v)}%"
    if f == "bool":
        return "1" if v else "0"
    return str(v)


_STYLE = {"grid": ("normal(auto)", "grid"), "snug": ("normal(auto)", "snug"), "trees": ("tree(auto)", "organic")}  # organic trees: cleaner on figures


def support_tray(overrides: dict) -> int | None:
    """The CANVAS tray (0-3) chosen to print support, or None for "same as model"."""
    mat = overrides.get("support_material")
    if overrides.get("supports") is False or not mat or mat == "model":
        return None
    return int(mat) - 1


def to_orca(overrides: dict, process: str, support_tool: int | None = None) -> dict[str, str]:
    """OrcaSlicer process keys for normalized overrides. `process` supplies the speeds for speed_pct;
    `support_tool` is the Orca tool (1-based, from the slice plan) for the chosen support slot."""
    out: dict[str, str] = {}
    for k, v in overrides.items():
        s = BY_ID[k]
        if "key" in s.orca:
            out[s.orca["key"]] = _fmt(s, v)
    on = overrides.get("supports")
    if on is not None:
        out["enable_support"] = "1" if on else "0"
    if on is not False:
        style = overrides.get("support_style")
        if style:
            out["support_type"], out["support_style"] = _STYLE[style]
        coverage = overrides.get("support_coverage")
        if coverage:
            out["support_critical_regions_only"] = "1" if coverage == "critical" else "0"
        if coverage == "critical":
            out["support_type"], out["support_style"] = _STYLE["trees"]
        if coverage == "painted":
            kind, look = _STYLE[style or preset_values(process)["support_style"]]
            out["support_type"], out["support_style"] = kind.replace("(auto)", "(manual)"), look
        if support_tool is not None:
            out["support_filament"] = out["support_interface_filament"] = str(support_tool)
    pct = overrides.get("speed_pct")
    if pct is not None:
        p = orca.resolve_profile(orca.profiles_root(orca.find_exe()), VENDOR, "process", process)
        for key in SPEED_KEYS:
            try:
                out[key] = f"{float(p[key]) * pct / 100:g}"
            except (KeyError, TypeError, ValueError):
                pass  # the preset has no usable value for this speed
    return out


def _num(v, whole: bool, default):
    try:
        f = float(str(v).rstrip("%"))
    except (TypeError, ValueError):
        return default
    return int(f) if whole else f


def preset_values(process: str) -> dict[str, object]:
    """The preset's value for every spec id (defaults where the preset has no value)."""
    p = orca.resolve_profile(orca.profiles_root(orca.find_exe()), VENDOR, "process", process)
    out: dict[str, object] = {}
    for s in SPEC:
        key = s.orca.get("key")
        if key:
            fb = _FALLBACK[s.id]
            raw = p.get(key)
            if raw is None or raw == "":
                out[s.id] = fb
            elif s.kind == "toggle":
                out[s.id] = str(raw).lower() in ("1", "true")
            elif s.kind == "choice":
                out[s.id] = str(raw)
            else:
                out[s.id] = _num(raw, s.orca.get("fmt") in ("int", "pct"), fb)
    on = str(p.get("enable_support", "0")).lower() in ("1", "true")
    out["supports"] = on
    if str(p.get("support_type", "")).startswith("tree"):
        out["support_style"] = "trees"
    else:
        out["support_style"] = "snug" if p.get("support_style") == "snug" else "grid"
    out["support_material"] = "model"
    critical = str(p.get("support_critical_regions_only", "0")).lower() in ("1", "true")
    out["support_coverage"] = "painted" if "manual" in str(p.get("support_type", "")) else "critical" if critical else "auto"
    out["speed_pct"] = 100
    return out


def spec_json() -> dict:
    return {"groups": [list(g) for g in GROUPS], "settings": [asdict(s) for s in SPEC]}
