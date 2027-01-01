"""Slice planning: phone settings -> OrcaSlicer overrides, file colours -> tools and filaments.

Pure logic (profiles are only read). The worker slices with the plan; the G-code is then checked
against `expected_tools` to catch painting lost in the slice.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from orcaslicer_mcp import orca
from printhub import defaults
from printhub.cc2.state import Slot
from printhub.library.edits import validate_parts
from printhub.library.part_settings import read_choice
from printhub.library.settings_spec import normalize
from printhub.library.threemf import ModelInfo, Plate

VENDOR = "Elegoo"
MACHINE = "Elegoo Centauri Carbon 2 0.4 nozzle"
COLOUR_DISTANCE = 60  # RGB, 0-255 units (same as web/src/slotMatch.ts)
FALLBACK_COLOUR = "#808080"
PLATE_TYPES = {"textured": "Textured PEI Plate", "smooth": "High Temp Plate"}  # -> OrcaSlicer curr_bed_type


@dataclass
class SliceRequest:
    plate: int
    process: str
    overrides: dict[str, object]  # normalized (settings_spec ids)
    slots: dict[int, int]  # file filament index -> tray_id
    arrange: bool = False  # let OrcaSlicer re-arrange the plate instead of keeping the designer's layout
    parts: list[dict] | None = None  # edited plate (content validated where it is used)
    bed_level: bool = True
    plate_type: str = "textured"  # build plate: "textured" or "smooth" (sets the bed temperature)
    orient: bool = False  # OrcaSlicer's auto-orient (STL, or a one-plate 3MF that is re-arranged)
    profiles: dict[int, str] = field(default_factory=dict)  # tray_id -> filament profile chosen by hand
    keep_support_marks: bool = True  # the designer's painted supports, blockers and enforcers
    use_part_settings: bool = True  # settings of single parts: the designer's, and the user's on top
    part_settings: dict[str, dict] = field(default_factory=dict)  # the user's (part_settings.check_edits)
    added: dict = field(default_factory=dict, compare=False)  # model id -> edits.AddedModel; set by the worker, never in the JSON

    @classmethod
    def from_json(cls, d: dict) -> "SliceRequest":
        if not isinstance(d, dict):
            raise ValueError("request must be an object")
        plate = d.get("plate", 1)
        if isinstance(plate, bool) or not isinstance(plate, int) or plate < 1:
            raise ValueError("plate must be an integer >= 1")
        process = d.get("process", defaults.balanced())
        if not isinstance(process, str) or not process.strip():
            raise ValueError("process must be a non-empty string")
        raw = d.get("overrides") or {}
        if not isinstance(raw, dict):
            raise ValueError("overrides must be an object")
        overrides = normalize(raw)
        rs = d.get("slots") or {}
        if not isinstance(rs, dict):
            raise ValueError("slots must be an object")
        slots: dict[int, int] = {}
        for k, v in rs.items():
            try:
                idx = int(k)
            except (TypeError, ValueError):
                raise ValueError(f"slot key {k!r} is not a colour number") from None
            if idx < 1:
                raise ValueError("colour numbers start at 1")
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 3:
                raise ValueError("tray_id must be 0-3")
            slots[idx] = v
        arrange = d.get("arrange", False)
        if not isinstance(arrange, bool):
            raise ValueError("arrange must be true or false")
        parts = d.get("parts")
        if parts is not None:
            parts = validate_parts(parts)   # shape only; ids and "at least one included" are checked per plate
        bed_level = d.get("bed_level", True)
        if not isinstance(bed_level, bool):
            raise ValueError("bed_level must be true or false")
        orient = d.get("orient", False)
        if not isinstance(orient, bool):
            raise ValueError("orient must be true or false")
        marks = d.get("keep_support_marks", True)
        if not isinstance(marks, bool):
            raise ValueError("keep_support_marks must be true or false")
        plate_type = d.get("plate_type", "textured")
        if plate_type not in PLATE_TYPES:
            raise ValueError("plate_type must be textured or smooth")
        rp = d.get("profiles") or {}
        if not isinstance(rp, dict):
            raise ValueError("profiles must be an object")
        profiles: dict[int, str] = {}
        for k, v in rp.items():
            try:
                tray = int(k)
            except (TypeError, ValueError):
                raise ValueError(f"profile key {k!r} is not a slot") from None
            if not 0 <= tray <= 3 or not isinstance(v, str) or not v.strip():
                raise ValueError("profiles must map slots 0-3 to filament profile names")
            profiles[tray] = v
        use, part_settings = read_choice(d)
        return cls(plate=plate, process=process, overrides=overrides, slots=slots, arrange=arrange,
                   parts=parts, bed_level=bed_level, plate_type=plate_type, profiles=profiles, orient=orient,
                   keep_support_marks=marks, use_part_settings=use, part_settings=part_settings)


@dataclass
class ToolPlan:
    extruder_map: dict[int, int]
    tool_trays: list[int]
    filaments: list[str]
    colours: list[str]
    expected_tools: set[int]
    merged: dict[int, list[int]]
    support_tool: int | None = None   # Orca tool (1-based) that prints support, when a slot was chosen
    support_only: int | None = None   # that tool when no plate colour uses it (loaded just for the support)


def _distance(a: str, b: str) -> float:
    ra, rb = orca._hex_rgb(a), orca._hex_rgb(b)
    return sum(((x - y) * 255) ** 2 for x, y in zip(ra, rb)) ** 0.5


def _norm(c: str) -> str:
    orca._hex_rgb(c)  # validates
    return "#" + c.strip().lstrip("#")[:6].upper()


_PREFERRED: dict = {}

# Colour word at the end of a profile name -> colour, for profiles that store no filament_colour.
NAME_COLOURS = {
    "black": "#000000", "white": "#FFFFFF", "grey": "#808080", "gray": "#808080", "red": "#E01010",
    "blue": "#1030E0", "green": "#10A020", "yellow": "#F5D800", "orange": "#FF8000", "purple": "#800080",
    "pink": "#FF69B4", "brown": "#7B4A1E", "silver": "#C0C0C0", "gold": "#D4AF37", "beige": "#E8D8B0",
    "cyan": "#00BCD4", "transparent": "#F0F0F0", "clear": "#F0F0F0", "natural": "#F0F0F0",
}


def _name_colour(name: str) -> str | None:
    word = name.strip().split()
    return NAME_COLOURS.get(word[-1].lower()) if word else None


def profile_colour(root, vendor: str, name: str) -> str | None:
    """#RRGGBB of a filament profile (its own colour, else the colour word at the end of its name); None when unknown."""
    own = orca.resolve_profile(root, vendor, "filament", name).get("filament_colour") or []
    return (own[0] if isinstance(own, list) else own) if own else _name_colour(name)


def _preferred_colours(root) -> dict[str, str | None]:
    """name -> colour of the user's own tuned PLA profiles (`pla_profile_prefix`; none unless it is set). Resolving each one re-reads the whole profile index (about 0.25 s a
    profile), so the answer is kept until a profile file in the vendor folder is added, removed or changed."""
    prefix = defaults.pla_prefix()
    if not prefix:
        return {}
    d = root / VENDOR / "filament"
    dirs = [d, orca.user_profile_dir("filament")]
    sig = (str(root), prefix, tuple(sorted((str(f), f.stat().st_mtime_ns) for x in dirs if x for f in x.rglob("*.json"))))
    if _PREFERRED.get("sig") != sig:
        out: dict[str, str | None] = {}
        for name in orca.list_profiles(root, VENDOR, "filament", prefix):
            out[name] = profile_colour(root, VENDOR, name)
        _PREFERRED.update(sig=sig, colours=out)
    return _PREFERRED["colours"]


def filament_for(slot: Slot | None, file_colour: str | None) -> tuple[str, str]:
    """(filament preset name, #RRGGBB). The colour is what is loaded, else the file's."""
    usable = slot is not None and slot.status != 0 and bool(slot.color)
    colour = _norm(slot.color) if usable else (_norm(file_colour) if file_colour else FALLBACK_COLOUR)
    if not usable:
        return "Elegoo PLA @ECC2", colour
    root = orca.profiles_root(orca.find_exe())
    material = (slot.material or "PLA").strip().upper()
    if material == "PLA":
        # Someone with tuned PLA profiles wants their temperatures and speeds, so take the nearest-colour one even
        # when the loaded colour is not a close match, instead of the generic Elegoo PLA.
        best = None
        for name, own in sorted(_preferred_colours(root).items()):
            d = _distance(colour, own) if own else 1e9
            if best is None or d < best[0]:
                best = (d, name)
        if best:
            return best[1], colour
    generic = f"Elegoo {material} @ECC2"
    if generic in orca.list_profiles(root, VENDOR, "filament", generic):
        return generic, colour
    return "Elegoo PLA @ECC2", colour


def plan_tools(info: ModelInfo, plate: Plate, slots: dict[int, int], canvas: list[Slot],
               colours: list[int] | None = None, support_tray: int | None = None,
               profiles: dict[int, str] | None = None) -> ToolPlan:
    """`colours`: the file colours still on the plate (an edited plate's included parts); default all of them.
    `support_tray`: the CANVAS tray chosen for support material; it becomes a tool of its own when no colour uses it."""
    colours = sorted(set(plate.colours if colours is None else colours))
    by_tray: dict[int, list[int]] = {}
    for c in colours:
        if c not in slots:
            raise ValueError(f"pick a slot for colour {c}")
        by_tray.setdefault(slots[c], []).append(c)
    trays = sorted(by_tray, key=lambda t: by_tray[t][0])  # ordered by lowest file colour
    tool_of = {t: i + 1 for i, t in enumerate(trays)}
    count = max([len(info.filaments), *colours], default=0)
    extruder_map = {i: 1 for i in range(1, count + 1)}
    for t, cs in by_tray.items():
        for c in cs:
            extruder_map[c] = tool_of[t]
    file_colour = {f.index: f.colour for f in info.filaments}
    loaded = {s.tray_id: s for s in canvas}
    filaments, hexes = [], []
    for t in trays:
        name, colour = filament_for(loaded.get(t), file_colour.get(by_tray[t][0]))
        filaments.append((profiles or {}).get(t, name))
        hexes.append(colour)
    expected = set(tool_of.values())
    support_tool = support_only = None
    if support_tray is not None:
        if support_tray not in tool_of:
            name, colour = filament_for(loaded.get(support_tray), None)
            trays = [*trays, support_tray]
            filaments.append((profiles or {}).get(support_tray, name))
            hexes.append(colour)
            support_only = tool_of[support_tray] = len(trays)
        support_tool = tool_of[support_tray]
    return ToolPlan(extruder_map=extruder_map, tool_trays=trays, filaments=filaments, colours=hexes,
                    expected_tools=expected, merged={t: cs for t, cs in by_tray.items() if len(cs) > 1},
                    support_tool=support_tool, support_only=support_only)
