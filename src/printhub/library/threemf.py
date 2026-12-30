"""Read plates and per-plate colours from 3MF (Bambu, Orca, Prusa, plain) and STL files.

Rules (spec 5.2a): parts are matched to mesh components by id, modifier parts are ignored, a
part's extruder 0/missing inherits the object's, an object's own colour counts only if some
triangle is unpainted, paint state N means filament N, meshes are streamed with iterparse.
"""
from __future__ import annotations

import json
import re
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

from .paint import PaintError, decode_states

CORE = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
PROD_PATH = "{http://schemas.microsoft.com/3dmanufacturing/production/2015/06}path"
MMU_ATTR = "{http://schemas.slic3r.org/3mf/2017/06}mmu_segmentation"

SUPPORT_ATTR = "{http://schemas.slic3r.org/3mf/2017/06}custom_supports"   # PrusaSlicer's painted supports
SUPPORT_SUBTYPES = {"support_blocker", "support_enforcer"}
MODIFIER_SUBTYPES = {"support_blocker", "support_enforcer", "modifier_part", "negative_part"}
# Object/part metadata keys that are geometry or assignment, not print settings.
KEEP_KEYS = {"name", "extruder", "matrix", "source_file", "source_object_id", "source_volume_id",
             "source_offset_x", "source_offset_y", "source_offset_z", "plater_id", "plater_name",
             "locked", "thumbnail_file", "thumbnail_no_light_file", "top_file", "pick_file",
             "object_id", "instance_id", "identify_id", "volume_type", "text_information"}
_APP_KINDS = (("BambuStudio", "bambu"), ("OrcaSlicer", "orca"), ("PrusaSlicer", "prusa"))
_MAX_PAINT_CACHE = 4096


class ThreeMFError(ValueError):
    """The file is not a readable model, or a plate/paint code in it is invalid."""


@dataclass
class Filament:
    index: int          # 1-based, as in the file
    colour: str | None
    type: str


@dataclass
class Plate:
    index: int
    name: str
    objects: list[str]
    colours: list[int]
    missing_colours: list[int]
    thumbnail: str | None
    height_mm: float | None = None   # tallest part, set by the parts build (library/parts.py)
    support_marks: bool | None = None   # the designer painted supports or placed blockers/enforcers; None = read before this was checked


@dataclass
class ModelInfo:
    kind: str           # "bambu" | "orca" | "prusa" | "plain" | "stl"
    app: str
    filaments: list[Filament]
    plates: list[Plate]
    colours_known: bool
    designer: dict[str, str] = field(default_factory=dict)
    object_settings: dict[str, list[str]] = field(default_factory=dict)

    def plate(self, index: int) -> Plate:
        for p in self.plates:
            if p.index == index:
                return p
        raise ThreeMFError(f"no plate {index} in this model")

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> "ModelInfo":
        return cls(kind=d["kind"], app=d["app"],
                   filaments=[Filament(**f) for f in d["filaments"]],
                   plates=[Plate(**p) for p in d["plates"]],
                   colours_known=d["colours_known"], designer=dict(d.get("designer", {})),
                   object_settings={k: list(v) for k, v in d.get("object_settings", {}).items()})


# ---------------------------------------------------------------- model XML scanning

@dataclass
class _Obj:
    id: str
    name: str | None = None
    components: list[tuple[str | None, str]] = field(default_factory=list)  # (path or None, objectid)
    states: set[int] = field(default_factory=set)    # non-zero paint states seen
    unpainted: bool = False                          # some triangle prints in the owner's colour
    has_mesh: bool = False
    marked: bool = False                             # some triangle has painted supports
    error: str | None = None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _scan_model(z: zipfile.ZipFile, name: str) -> tuple[dict[str, _Obj], str]:
    """Stream one model file: objects (with components and paint) and the Application stamp."""
    objs: dict[str, _Obj] = {}
    cur: _Obj | None = None
    app = ""
    cache: dict[str, tuple[set[int], bool]] = {}
    container = None
    n = 0
    try:
        with z.open(name) as f:
            for ev, el in ET.iterparse(f, events=("start", "end")):
                tag = _local(el.tag)
                if ev == "start":
                    if tag == "object":
                        cur = objs.setdefault(el.get("id", ""), _Obj(el.get("id", "")))
                        cur.name = el.get("name")
                    elif tag in ("vertices", "triangles"):
                        container = el
                    elif tag == "mesh" and cur is not None:
                        cur.has_mesh = True
                    continue
                if tag == "triangle":
                    if cur is not None and not cur.marked and (el.get("paint_supports") or el.get(SUPPORT_ATTR)):
                        cur.marked = True
                    if cur is not None and cur.error is None:
                        code = el.get("paint_color") or el.get(MMU_ATTR) or el.get("slic3rpe:mmu_segmentation")
                        if not code:
                            cur.unpainted = True
                        else:
                            hit = cache.get(code)
                            if hit is None:
                                try:
                                    st = decode_states(code)
                                except PaintError as e:
                                    cur.error = str(e)
                                    st = set()
                                hit = (st - {0}, 0 in st)
                                if len(cache) < _MAX_PAINT_CACHE:
                                    cache[code] = hit
                            cur.states |= hit[0]
                            cur.unpainted |= hit[1]
                elif tag == "component" and cur is not None:
                    path = el.get(PROD_PATH)
                    cur.components.append((path.lstrip("/") if path else None, el.get("objectid", "")))
                elif tag == "object":
                    cur = None
                elif tag == "metadata" and el.get("name") == "Application" and not app:
                    app = (el.text or "").strip()
                el.clear()
                if tag in ("triangle", "vertex"):
                    n += 1
                    if n % 50000 == 0 and container is not None:
                        container.clear()
    except (ET.ParseError, KeyError, zipfile.BadZipFile) as e:
        raise ThreeMFError(f"cannot read {name}: {e}") from e
    return objs, app


def root_model_path(z: zipfile.ZipFile) -> str:
    """The root model part from `_rels/.rels` (leading "/" removed)."""
    try:
        rels = ET.fromstring(z.read("_rels/.rels"))
        for r in rels.iter():
            if _local(r.tag) == "Relationship" and (r.get("Type") or "").endswith("/3dmodel") and r.get("Target"):
                return r.get("Target").lstrip("/")
    except (KeyError, ET.ParseError):
        pass
    for n in z.namelist():
        if n.lower() == "3d/3dmodel.model":
            return n
    raise ThreeMFError("no root 3D model in this 3MF")


# ---------------------------------------------------------------- config files

def _md(parent: ET.Element) -> dict[str, str]:
    return {m.get("key"): m.get("value", "") for m in parent.findall("metadata") if m.get("key")}


def _int(v: str | None, default: int = 0) -> int:
    try:
        return int(v) if v not in (None, "") else default
    except ValueError:
        return default


def _bambu_filaments(z: zipfile.ZipFile, names: set[str]) -> tuple[list[Filament], dict[str, str]]:
    if "Metadata/project_settings.config" not in names:
        return [], {}
    try:
        ps = json.loads(z.read("Metadata/project_settings.config"))
    except ValueError as e:
        raise ThreeMFError(f"project_settings.config is not valid JSON: {e}") from e
    types = ps.get("filament_type", [])
    fils = [Filament(i, str(c)[:7].upper() or None, str(types[i - 1]) if i - 1 < len(types) else "")
            for i, c in enumerate(ps.get("filament_colour", []), 1)]
    designer = {k: str(ps[k]) for k in ("layer_height", "wall_loops", "sparse_infill_density", "sparse_infill_pattern", "enable_support")
                if ps.get(k) not in (None, "")}
    return fils, designer


def _prusa_filaments(z: zipfile.ZipFile, names: set[str]) -> list[Filament]:
    if "Metadata/Slic3r_PE.config" not in names:
        return []
    text = z.read("Metadata/Slic3r_PE.config").decode("utf-8", "replace")

    def values(key: str) -> list[str]:
        m = re.search(rf"^;\s*{key}\s*=\s*(.*)$", text, re.M)
        return [v.strip().strip('"') for v in m.group(1).split(";")] if m else []

    cols, types = values("filament_colour"), values("filament_type")
    return [Filament(i, c[:7].upper() or None, types[i - 1] if i - 1 < len(types) else "")
            for i, c in enumerate(cols, 1) if c]


# ---------------------------------------------------------------- colour computation

def _mesh_states(z, objs_by_file: dict[str, dict[str, _Obj]], path: str | None, root: str, oid: str) -> _Obj | None:
    f = path or root
    if f not in objs_by_file:
        objs_by_file[f] = _scan_model(z, f)[0] if f in z.namelist() else {}
    return objs_by_file[f].get(oid)


def _used(name: str, base: int, m: _Obj | None) -> set[int]:
    """Colours of one mesh whose own (unpainted) colour is `base`."""
    if m is None or not m.has_mesh:
        return {base}
    if m.error:
        raise ThreeMFError(f"object {name!r}: malformed paint code ({m.error})")
    return set(m.states) | ({base} if m.unpainted else set())


def _bambu_objects(z, root: str, root_objs: dict[str, _Obj], ms: ET.Element):
    """config object id -> (name, colours, settings keys, has support marks)."""
    by_file: dict[str, dict[str, _Obj]] = {root: root_objs}
    out: dict[str, tuple[str, set[int], list[str], bool]] = {}
    for ob in ms.findall("object"):
        oid = ob.get("id", "")
        omd = _md(ob)
        root_obj = root_objs.get(oid)
        name = omd.get("name") or (root_obj.name if root_obj else None) or f"Object {oid}"
        own = _int(omd.get("extruder"), 1) or 1
        parts = {p.get("id"): (p.get("subtype", "normal_part"), _md(p)) for p in ob.findall("part")}
        settings = set(omd) - KEEP_KEYS
        for _, pmd in parts.values():
            settings |= set(pmd) - KEEP_KEYS
        colours: set[int] = set()
        comps = root_obj.components if root_obj else []
        marked = any(sub in SUPPORT_SUBTYPES for sub, _ in parts.values()) or bool(root_obj and root_obj.marked)
        if comps:
            for path, cid in comps:
                subtype, pmd = parts.get(cid, ("normal_part", {}))
                if subtype in MODIFIER_SUBTYPES:
                    continue
                base = _int(pmd.get("extruder"), 0) or own
                m = _mesh_states(z, by_file, path, root, cid)
                colours |= _used(name, base, m)
                marked |= bool(m and m.marked)
        else:
            colours |= _used(name, own, root_obj)
        out[oid] = (name, colours, sorted(settings), marked)
    return out


def _prusa_objects(root_objs: dict[str, _Obj], z, names: set[str]):
    cfg: dict[str, tuple[str | None, int, set[int]]] = {}
    if "Metadata/Slic3r_PE_model.config" in names:
        try:
            ms = ET.fromstring(z.read("Metadata/Slic3r_PE_model.config"))
        except ET.ParseError as e:
            raise ThreeMFError(f"Slic3r_PE_model.config: {e}") from e
        for ob in ms.findall("object"):
            omd = _md(ob)
            vols = {_int(_md(v).get("extruder")) for v in ob.findall("volume")} - {0}
            cfg[ob.get("id", "")] = (omd.get("name"), _int(omd.get("extruder"), 1) or 1, vols)
    out: dict[str, tuple[str, set[int], list[str], bool]] = {}
    for oid, ro in root_objs.items():
        cname, own, vols = cfg.get(oid, (None, 1, set()))
        name = cname or ro.name or f"Object {oid}"
        base = vols or {own}
        if not ro.has_mesh:
            colours = set(base)
        else:
            if ro.error:
                raise ThreeMFError(f"object {name!r}: malformed paint code ({ro.error})")
            colours = set(ro.states) | (base if ro.unpainted or not ro.states else set())
        out[oid] = (name, colours, [], ro.marked)
    return out


# ---------------------------------------------------------------- public readers

def _kind(app: str) -> str:
    return next((k for prefix, k in _APP_KINDS if app.startswith(prefix)), "plain")


def _thumb(names: set[str], idx: int, single: bool) -> str | None:
    t = f"Metadata/plate_{idx}.png"
    if t in names:
        return t
    return "Metadata/thumbnail.png" if single and "Metadata/thumbnail.png" in names else None


def read_3mf(path: Path) -> ModelInfo:
    try:
        with zipfile.ZipFile(path) as z:
            return _read_3mf(z)
    except zipfile.BadZipFile as e:
        raise ThreeMFError(f"not a valid 3MF (zip) file: {e}") from e


def _read_3mf(z: zipfile.ZipFile) -> ModelInfo:
    names = set(z.namelist())
    root = root_model_path(z)
    root_objs, app = _scan_model(z, root)
    kind = _kind(app)

    filaments: list[Filament] = []
    designer: dict[str, str] = {}
    ms: ET.Element | None = None
    if "Metadata/model_settings.config" in names:
        try:
            ms = ET.fromstring(z.read("Metadata/model_settings.config"))
        except ET.ParseError as e:
            raise ThreeMFError(f"model_settings.config: {e}") from e
        filaments, designer = _bambu_filaments(z, names)
        objects = _bambu_objects(z, root, root_objs, ms)
    elif "Metadata/Slic3r_PE.config" in names or "Metadata/Slic3r_PE_model.config" in names:
        filaments = _prusa_filaments(z, names)
        objects = _prusa_objects(root_objs, z, names)
    else:
        objects = {oid: (o.name or f"Object {oid}", set(), [], o.marked) for oid, o in root_objs.items()}

    known = bool(filaments)

    def plate_colours(oids: list[str]) -> list[int]:
        if not oids:
            return []
        if not known:
            return [1]
        return sorted({c for o in oids for c in objects[o][1]})

    plate_defs: list[tuple[int, str, list[str]]] = []
    if ms is not None:
        for pl in ms.findall("plate"):
            md = _md(pl)
            idx = _int(md.get("plater_id"), len(plate_defs) + 1)
            oids: list[str] = []
            for inst in pl.findall("model_instance"):
                o = _md(inst).get("object_id")
                if o in objects and o not in oids:
                    oids.append(o)
            plate_defs.append((idx, md.get("plater_name") or f"Plate {idx}", oids))
    if not plate_defs:
        plate_defs = [(1, "Plate 1", list(objects))]

    plates = []
    for idx, pname, oids in plate_defs:
        cols = plate_colours(oids)
        plates.append(Plate(idx, pname, [objects[o][0] for o in oids], cols,
                            [c for c in cols if c > len(filaments)] if known else [],
                            _thumb(names, idx, len(plate_defs) == 1), support_marks=any(objects[o][3] for o in oids)))
    settings = {name: keys for name, _, keys, _ in objects.values() if keys}
    return ModelInfo(kind, app, filaments, plates, known, designer, settings)


_MARKS = re.compile(rb'(?:paint_supports|custom_supports)="[^"]')


def read_support_marks(path: Path) -> dict[int, bool]:
    """{plate: it has support marks}, empty when no plate has any. A file with none anywhere (nearly all of them) is only searched, not parsed."""
    with zipfile.ZipFile(path) as z:
        found = "Metadata/model_settings.config" in z.namelist() and b'subtype="support_' in z.read("Metadata/model_settings.config")
        for name in z.namelist():
            if found or not name.lower().endswith(".model"):
                continue
            with z.open(name) as f:
                tail = b""
                while not found and (chunk := f.read(1 << 22)):
                    found = bool(_MARKS.search(tail + chunk))
                    tail = chunk[-32:]
    info = read_3mf(path) if found else None
    return {p.index: bool(p.support_marks) for p in info.plates} if info else {}


def read_stl(path: Path) -> ModelInfo:
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        raise ThreeMFError(f"{path.name}: empty or missing STL")
    name = path.stem
    return ModelInfo("stl", "", [], [Plate(1, "Plate 1", [name], [1], [], None, support_marks=False)], False)


def read_model_file(path: Path) -> dict:
    """Process-pool entry point: dispatch on suffix, return JSON-able data."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".3mf":
        return read_3mf(path).to_json()
    if suffix == ".stl":
        return read_stl(path).to_json()
    raise ThreeMFError(f"unsupported model file type: {path.suffix or path.name}")
