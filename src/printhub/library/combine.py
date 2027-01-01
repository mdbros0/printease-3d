"""Combine plates: several plates (of one model or of several Library models) into one arranged single-plate 3MF.

OrcaSlicer 2.5.2 refuses several 3MF inputs, so the file is built here: the first 3MF model's ticked plates come from
one stripped copy of its file (`edits.extract_plates`, colours mapped to the shared list), other models' plates join
as one-colour rigid pieces (`edits.add_models`). OrcaSlicer then arranges it; anything it leaves off means it does
not fit. The slice of the new model checks every part and colour as for any model.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
import json
import re
import zipfile
from pathlib import Path

from orcaslicer_mcp import orca

from . import edits
from .joined import join_settings, parts_on
from .part_settings import NOZZLE, NOZZLE_MARK, PartPlan
from .parts import flatten_model, plate_origin, plate_parts, stl_to_3mf
from .slicing import MACHINE, VENDOR
from .strip import strip_3mf
from .threemf import ModelInfo

MAX_COLOURS = 4   # CANVAS slots
SETTINGS = "Metadata/project_settings.config"


class CombineError(ValueError):
    """Why these plates cannot be combined (shown to the user as is)."""


# ---------------------------------------------------------------- one object at a time (print_sequence "by object")
@dataclass(frozen=True)
class Limits:
    rod: float       # extruder_clearance_height_to_rod: everything but the last object must be lower
    radius: float    # extruder_clearance_radius: room around each object
    lid: float       # extruder_clearance_height_to_lid: nothing taller
    bed: tuple[float, float]
    exclude: list[tuple[float, float, float, float]]   # no-print rectangles (x0, y0, x1, y1)


@dataclass(frozen=True)
class Piece:
    key: int         # index of its plate in the request
    name: str
    tool: int
    w: float
    d: float
    h: float


def _pts(v) -> list[tuple[float, float]]:
    out = []
    for p in v or []:
        try:
            x, y = str(p).split("x")
            out.append((float(x), float(y)))
        except ValueError:
            pass
    return out


def machine_limits() -> Limits:
    """The CC2's limits as its machine profile states them (no numbers written here)."""
    p = orca.resolve_profile(orca.profiles_root(orca.find_exe()), VENDOR, "machine", MACHINE)
    area = _pts(p.get("printable_area"))
    ex = _pts(p.get("bed_exclude_area"))
    return Limits(rod=float(p["extruder_clearance_height_to_rod"]), radius=float(p["extruder_clearance_radius"]),
                  lid=float(p["extruder_clearance_height_to_lid"]),
                  bed=(max(x for x, _ in area), max(y for _, y in area)),
                  exclude=[(min(x for x, _ in ex), min(y for _, y in ex), max(x for x, _ in ex), max(y for _, y in ex))] if ex else [])


def order_objects(pieces: list[Piece], lim: Limits) -> list[Piece]:
    """Print order: same colours together, the tallest object's colour last, the tallest object last.
    Only the last object may reach the rod; nothing may pass the lid."""
    if not pieces:
        return []
    tall = max(pieces, key=lambda p: p.h)
    if tall.h > lim.lid:
        raise CombineError(f"Doesn't fit one at a time: {tall.name} is {tall.h:.0f} mm, taller than the {lim.lid:g} mm under the lid")
    rest = [p for p in pieces if p is not tall]
    over = max(rest, key=lambda p: p.h, default=None)
    if over is not None and over.h >= lim.rod:
        raise CombineError(f"Doesn't fit one at a time: {over.name} is {over.h:.0f} mm, only the last object may exceed {lim.rod:g} mm")
    tools: list[int] = []
    for p in rest:
        if p.tool not in tools and p.tool != tall.tool:
            tools.append(p.tool)
    tools.append(tall.tool)
    ordered = []
    for t in tools:
        ordered += sorted((p for p in rest if p.tool == t), key=lambda p: p.h)
    return ordered + [tall]


def place(pieces: list[Piece], lim: Limits, margin: float = 15.0) -> list[tuple[float, float]]:
    """Centres (G-code frame) in rows, left to right, at least the clearance radius apart, clear of the no-print area.
    The 15 mm edge margin is measured: OrcaSlicer 2.5.2 dropped or refused pieces 3-10 mm from the edge (Dec 16)."""
    gap = lim.radius + 1
    bw, bh = lim.bed
    out: list[tuple[float, float]] = []
    x, y, row_d = margin, margin, 0.0

    def blocked(x0, y0, x1, y1) -> bool:
        return any(x0 < e[2] and x1 > e[0] and y0 < e[3] and y1 > e[1] for e in lim.exclude)

    for p in pieces:
        for _ in range(3):
            if x + p.w > bw - margin:
                x, y, row_d = margin, y + row_d + gap, 0.0
            if blocked(x, y, x + p.w, y + p.d):
                x = max(e[2] for e in lim.exclude) + 1
                continue
            break
        if x + p.w > bw - margin or y + p.d > bh - margin or blocked(x, y, x + p.w, y + p.d):
            raise CombineError(f"Doesn't fit one at a time: the parts need {lim.radius:g} mm around each one")
        out.append((x + p.w / 2, y + p.d / 2))
        x += p.w + gap
        row_d = max(row_d, p.d)
    return out


def _empty_3mf(dst: Path) -> Path:
    """A one-plate Bambu-style project with nothing on it (one-at-a-time pieces are added to it)."""
    core = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
    prod = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr("3D/3dmodel.model", f'<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xml:lang="en-US" xmlns="{core}" xmlns:p="{prod}">'
                   '<metadata name="Application">BambuStudio-02.00.00.00</metadata><resources></resources><build></build></model>')
        z.writestr("Metadata/model_settings.config", '<?xml version="1.0" encoding="UTF-8"?><config><plate>'
                   '<metadata key="plater_id" value="1"/></plate></config>')
    return dst


def _one_at_a_time(items, maps, work: Path, lim: Limits, plans: dict, lost: list | None) -> Path:
    pieces: list[Piece] = []
    flats = {}
    for k, (row, src, inf, n) in enumerate(items):
        if len(inf.plate(n).colours) > 1:
            raise CombineError(f"{row['name']} plate {n} has several colours; One at a time needs each plate to be one colour")
        try:
            flat = flatten_model(src, inf, name=f"{row['name']} {inf.plate(n).name}", plate=n)
        except ValueError as e:
            raise CombineError(f"{row['name']} plate {n}: {e}") from e
        lo, hi = flat.verts.min(axis=0), flat.verts.max(axis=0)
        flats[k] = flat
        pieces.append(Piece(k, flat.name, next(iter(maps[k].values())), float(hi[0] - lo[0]), float(hi[1] - lo[1]), float(hi[2] - lo[2])))
    ordered = order_objects(pieces, lim)
    spots = place(ordered, lim)
    added: dict[str, edits.AddedModel] = {}
    tools: dict[str, int] = {}
    ids: list[str] = []
    for p in ordered:
        row, src, inf, n = items[p.key]
        key = hashlib.sha1(f"{row['id']}:{n}".encode()).hexdigest()[:12]
        added[key] = edits.AddedModel(src, inf, p.name, plate=n, plan=plans.get((row["id"], n)) or PartPlan())
        tools[key] = p.tool
        ids.append(f"+{key}#0")
    joined = edits.add_models(_empty_3mf(work / "empty.3mf"), work / "joined.3mf", added, ids, tools, keep_order=True, lost=lost)
    # put each piece where `place` said (add_models stands them all at the bed centre); a project file's plate 1
    # is the bed itself, so file xy = G-code xy (the slice's extract applies the stripped-file shift)
    with zipfile.ZipFile(joined) as z:
        rp = edits.root_model_path(z)
        data = z.read(rp)
    cut = data.rfind(b"<build")
    k = iter(spots)

    def move(m: re.Match) -> bytes:
        x, y = next(k)
        return re.sub(rb'transform="[^"]*"', f'transform="1 0 0 0 1 0 0 0 1 {x:.4f} {y:.4f} 0"'.encode(), m.group(0))
    data = data[:cut] + re.sub(rb"<item\b[^>]*/>", move, data[cut:])
    placed = work / "placed.3mf"
    with zipfile.ZipFile(joined) as zi, zipfile.ZipFile(placed, "w", zipfile.ZIP_DEFLATED) as zo:
        for info in zi.infolist():
            zo.writestr(info.filename, data if info.filename == rp else zi.read(info.filename), zipfile.ZIP_DEFLATED)
    return placed


def _key(info: ModelInfo, index: int) -> tuple[str, str]:
    f = next((f for f in info.filaments if f.index == index), None)
    colour = (f.colour if f and f.colour else "#FFFFFF").upper()
    return colour, (f.type if f else "PLA") or "PLA"


def union_filaments(plates: list[tuple[ModelInfo, int]]) -> tuple[list[tuple[str, str]], list[dict[int, int]]]:
    """The shared filament list (colour, type) in first-seen order, and per plate its file index -> shared tool (1-based)."""
    union: list[tuple[str, str]] = []
    maps: list[dict[int, int]] = []
    for info, n in plates:
        m: dict[int, int] = {}
        for c in info.plate(n).colours or [1]:
            k = _key(info, c)
            if k not in union:
                union.append(k)
            m[c] = union.index(k) + 1
        maps.append(m)
    if len(union) > MAX_COLOURS:
        raise CombineError(f"Needs {len(union)} colours; CANVAS holds {MAX_COLOURS}")
    return union, maps


def _items(path: Path) -> int:
    with zipfile.ZipFile(path) as z:
        data = z.read(edits.root_model_path(z))
    return len(re.findall(rb"<item\b", data[data.rfind(b"<build"):]))


def _settings_of(path: Path | None) -> dict:
    if path is None:
        return {}
    try:
        with zipfile.ZipFile(path) as z:
            return json.loads(z.read(SETTINGS))
    except (TypeError, KeyError, ValueError, OSError, zipfile.BadZipFile):
        return {}


def _with_filaments(src: Path, dst: Path, union: list[tuple[str, str]], base: Path | None = None, mark: bool = False) -> Path:
    """`src` with its project settings' filament list replaced by `union` (the rest kept). With `base` (the first
    3MF the plates came from), its project settings are used instead, so the designer's own choices (supports,
    infill...) stay in the file and show as the designer's settings, as on the original model. `mark`: the layer heights
    of its parts are for our nozzle, whatever nozzle the base's designer used."""
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zo:
        ps: dict = {}
        for info in zi.infolist():
            if info.filename == SETTINGS:
                try:
                    ps = json.loads(zi.read(SETTINGS))
                except ValueError:
                    ps = {}
            elif not info.is_dir():
                zo.writestr(info.filename, zi.read(info.filename), zipfile.ZIP_DEFLATED)
        ps = _settings_of(base) or ps
        ps["filament_colour"] = [c for c, _ in union]
        ps["filament_type"] = [t for _, t in union]
        if mark:
            ps[NOZZLE_MARK] = f"{NOZZLE:g}"
        zo.writestr(SETTINGS, json.dumps(ps, indent=1), zipfile.ZIP_DEFLATED)
    return dst


SMALL_PART_MM = 15.0   # same rule as the phone's small-part brim


def has_small_part(items: list[tuple[dict, Path, ModelInfo, int]]) -> bool:
    """True when any part of the ticked source plates is under 15 x 15 mm. Inside the combined file a plate's
    pieces are joined into one object, so this is the only place the tiny ones can still be seen."""
    for _row, source, info, n in items:
        if source.suffix.lower() != ".3mf":
            continue
        try:
            parts, _origin = plate_parts(source, info, n)
        except Exception:   # a file that cannot be read just gets no brim suggestion
            continue
        if any(p.bbox[3] - p.bbox[0] < SMALL_PART_MM and p.bbox[4] - p.bbox[1] < SMALL_PART_MM for p in parts):
            return True
    return False


def _base_plan(source: Path, info: ModelInfo, plates: list[tuple[int, PartPlan]]) -> PartPlan:
    """One plan for the plates taken from one file: each part follows the setup of its own plate."""
    edits_, on, off = {}, set(), set()
    for n, plan in plates:
        objects = {"1"} if info.kind == "stl" else {p.split("#")[0] for p in parts_on(source, n)}
        (on if plan.use else off).update(objects)
        if plan.use:
            for oid in objects & set(plan.edits):
                edits_.setdefault(oid, plan.edits[oid])
    return PartPlan(edits=edits_, skip=off - on)


def _extra_models(row: dict, src: Path, inf: ModelInfo, n: int, plan: PartPlan) -> list[tuple[str, edits.AddedModel]]:
    """Another model's plate as one piece, or as one piece per part when its parts have settings one piece can't hold."""
    key = f"{row['id']}:{n}"
    ids = [key]
    models = [edits.AddedModel(src, inf, row["name"], plate=n, plan=plan)]
    if src.suffix.lower() == ".3mf" and join_settings(src, n, plan).lost:
        parts = plate_parts(src, inf, n)[0]
        ids = [f"{key}:{p.id}" for p in parts]
        models = [edits.AddedModel(src, inf, f"{row['name']} · {p.name}", plate=n, plan=plan, only=p.id) for p in parts]
    return [(hashlib.sha1(i.encode()).hexdigest()[:12], m) for i, m in zip(ids, models)]


def build_combined(items: list[tuple[dict, Path, ModelInfo, int]], process: str, work: Path,
                   mode: str = "layers", limits: Limits | None = None, supports: bool = False,
                   plans: dict[tuple[str, int], PartPlan] | None = None, lost: list | None = None) -> Path:
    """items = (model row, source file, its info, plate) in the order ticked. Returns the arranged 3MF.
    mode "layers": OrcaSlicer arranges, printed layer by layer. mode "object": one rigid one-colour object per plate,
    ordered and placed here for one-at-a-time printing (the slice needs print_sequence = by object).
    `plans`: (model id, plate) -> what its saved setup says about the settings of single parts (default: the designer's stay);
    `lost` is told which of them could not come along: [{"where", "names"}]."""
    plans = plans or {}
    if len(items) < 2 or len({(r["id"], n) for r, _s, _i, n in items}) < len(items):
        raise CombineError("Tick at least two different plates")
    work.mkdir(parents=True, exist_ok=True)
    union, maps = union_filaments([(i, n) for _r, _s, i, n in items])
    if mode == "object":
        return _with_filaments(_one_at_a_time(items, maps, work, limits or machine_limits(), plans, lost), work / "result.3mf", union, mark=True,
                               base=next((src for _r, src, _i, _n in items if src.suffix.lower() == ".3mf"), None))
    # the base: the first 3MF model (its plates may be multicolour); an all-STL combination starts from the first STL
    base_id = next((r["id"] for r, s, _i, _n in items if s.suffix.lower() == ".3mf"), items[0][0]["id"])
    base = [(k, it) for k, it in enumerate(items) if it[0]["id"] == base_id]
    extras = [(k, it) for k, it in enumerate(items) if it[0]["id"] != base_id]
    _row, source, info, _n = base[0][1]
    emap: dict[int, int] = {}
    for k, _it in base:
        emap.update(maps[k])
    if source.suffix.lower() == ".stl":
        source = stl_to_3mf(source, work / "base_stl.3mf")
    plan = _base_plan(source, info, [(n, plans.get((r["id"], n)) or PartPlan()) for _k, (r, _s, _i, n) in base])
    stripped = strip_3mf(source, work / "stripped.3mf", emap, plan=plan)
    model = edits.extract_plates(stripped, work / "plates.3mf",
                                 [(n, plate_origin(source, info, n) if source.suffix.lower() == ".3mf" and info.kind != "stl" else None)
                                  for _k, (_r, _s, _i, n) in base])
    if extras:
        added: dict[str, edits.AddedModel] = {}
        tools: dict[str, int] = {}
        ids: list[str] = []
        for k, (row, src, inf, n) in extras:
            if len(inf.plate(n).colours) > 1:
                raise CombineError(f"{row['name']} plate {n} has several colours; only the first model's plates can be multicolour")
            for key, am in _extra_models(row, src, inf, n, plans.get((row["id"], n)) or PartPlan()):
                added[key] = am
                tools[key] = next(iter(maps[k].values()))
                ids.append(f"+{key}#0")
        try:
            model = edits.add_models(model, work / "joined.3mf", added, ids, tools, lost=lost)
        except ValueError as e:
            raise CombineError(str(e)) from e
    model = _with_filaments(model, work / "combined.3mf", union)
    want = _items(model)
    try:
        # without supports in its settings OrcaSlicer packs parts ~0.4 mm apart, too close for tree supports
        extra = {"enable_support": "1", "support_type": "tree(auto)"} if supports else None
        arranged = orca.arrange_3mf(model, VENDOR, MACHINE, process, work / "arrange", process_extra=extra)
    except orca.OrcaError as e:
        raise CombineError(f"Doesn't fit on one plate ({e})") from e
    got = _items(arranged)
    if got < want:
        raise CombineError(f"Doesn't fit on one plate: {want - got} of {want} parts were left off")
    return _with_filaments(arranged, work / "result.3mf", union, mark=True,
                           base=next((src for _r, src, _i, _n in items if src.suffix.lower() == ".3mf"), None))
