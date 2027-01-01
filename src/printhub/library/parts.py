"""Parts of a plate and a light display-mesh file per plate, for the phone's 3D editor.

Frame: positions and transforms are in the G-code frame of the single-plate 3MF that `extract_plate`
builds (bed 0-256): world position minus the plate's grid origin on the file's own bed (spec 5.2a:
G-code xy = file xy - origin(file bed)). The extracted file itself holds positions that are further
shifted by -SHIFT (the nozzle offset), because the CLI adds SHIFT back in the G-code.

3MF transforms are row-vector order (`p' = p * R + t`, 12 numbers). `PartInfo.transform` is 4x4
row-major in the same convention: the translation is the LAST ROW (`[R | 0; t | 1]`), so a vertex
row `[x y z 1]` times the matrix gives the world point.

Display file (gzipped): `u32 jsonLen | json | zero pad to 4 | f32[9*total] | u8[total]` (see
`write_parts_file`). Meshes are streamed with iterparse and simplified by numpy vertex clustering.
"""
from __future__ import annotations

import gzip
import json
import math
import re
import struct
import zipfile
from array import array
from dataclasses import asdict, dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import quoteattr

import numpy as np

from .paint import PaintError, decode_states, split_leaves
from .threemf import (MMU_ATTR, MODIFIER_SUBTYPES, PROD_PATH, SUPPORT_SUBTYPES, ModelInfo, ThreeMFError, root_model_path)

ASSUMED_BED = 200.0   # a file without printable_area is laid out on a 200 mm bed
GAP = 1.2             # plate spacing = bed * GAP
SHIFT = (0.0, -1.5)    # the CC2's nozzle y offset
# What an extracted file says about its bed: the CC2's own size and no-print corner. Without it the CLI takes the
# file for a 200 mm bed and moves everything by 28 mm, but only after dropping (or refusing) the parts that start left of
# or in front of that smaller bed; with another corner it recentres the plate.
BED_SETTINGS = {"printable_area": ["0x0", "256x0", "256x256", "0x256"], "printable_height": "256",
                "bed_exclude_area": ["246x0", "256x0", "256x20", "246x20"]}
BUDGET = 150_000
IDENT12 = [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0, 0, 0, 0]


@dataclass
class PartInfo:
    id: str                 # "<objectid>#<instance index>"
    object_id: str
    name: str
    colours: list[int]      # file filament indexes the part uses
    transform: list[float]  # 4x4 row-major, translation in the last row (3MF row-vector order)
    bbox: list[float]       # [minx, miny, minz, maxx, maxy, maxz] in plate (G-code frame) coordinates
    tris: int               # triangles in the original mesh


# ---------------------------------------------------------------- matrices

def _mat(s: str | None) -> list[float]:
    try:
        v = [float(x) for x in (s or "").split()]
    except ValueError:
        v = []
    return v if len(v) == 12 else list(IDENT12)


def _apply(m: list[float], pts: np.ndarray) -> np.ndarray:
    """Row-vector convention: p' = p * R + t, for an (n, 3) array."""
    r = np.array(m[:9], dtype=np.float64).reshape(3, 3)
    return pts @ r + np.array(m[9:], dtype=np.float64)


def _compose(a: list[float], b: list[float]) -> list[float]:
    """Transform that applies `a` first, then `b`."""
    ra, rb = np.array(a[:9]).reshape(3, 3), np.array(b[:9]).reshape(3, 3)
    t = np.array(a[9:]) @ rb + np.array(b[9:])
    return [*(ra @ rb).ravel().tolist(), *t.tolist()]


def _to4(m: list[float]) -> list[float]:
    return [m[0], m[1], m[2], 0.0, m[3], m[4], m[5], 0.0, m[6], m[7], m[8], 0.0, m[9], m[10], m[11], 1.0]


# ---------------------------------------------------------------- plate origin

def _file_bed(z: zipfile.ZipFile) -> float:
    try:
        if "Metadata/project_settings.config" in z.namelist():
            area = json.loads(z.read("Metadata/project_settings.config")).get("printable_area") or []
            xs = [float(str(a).split("x")[0]) for a in area]
            if xs:
                return max(xs)
    except (ValueError, KeyError):
        pass
    return ASSUMED_BED


def plate_origin(zip_or_path, info: ModelInfo, plate: int) -> tuple[float, float]:
    """The shift to subtract from file-world x,y to get the G-code frame of `extract_plate` output.

    Plate N sits on a grid of the file's own bed (project_settings `printable_area`, else 200 mm):
    `cols = ceil(sqrt(plates))`, `row, col = divmod(N-1, cols)`, origin `(col*bed*1.2, -row*bed*1.2)`.
    The extracted 3MF additionally subtracts SHIFT, which the CLI adds back in the G-code:
    write item translations as G-code position - SHIFT there.
    STL and files without plates: (0, 0).
    """
    if isinstance(zip_or_path, zipfile.ZipFile):
        bed = _file_bed(zip_or_path)
    else:
        p = Path(zip_or_path)
        if p.suffix.lower() != ".3mf":
            return (0.0, 0.0)
        with zipfile.ZipFile(p) as z:
            bed = _file_bed(z)
    cols = max(1, math.ceil(math.sqrt(max(1, len(info.plates)))))
    row, col = divmod(max(1, plate) - 1, cols)
    return (col * bed * GAP, -row * bed * GAP + 0.0)


# ---------------------------------------------------------------- 3MF reading

@dataclass
class _Mesh:
    verts: np.ndarray       # (n, 3) float64
    tris: np.ndarray        # (m, 3) int64
    col: np.ndarray         # (m,) uint8 paint state, 0 = unpainted
    states: frozenset[int] = frozenset()   # every paint state in the mesh, 0 included, subdivisions too


@dataclass
class _Obj:
    id: str
    name: str | None = None
    components: list[tuple[str | None, str, list[float]]] = field(default_factory=list)
    mesh: _Mesh | None = None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class _Painter:
    """Per-triangle colour from a paint code: one non-zero state -> it; a mix -> the lowest non-zero.

    `seen` collects every state of every code since it was last reset (a mesh's colours, subdivisions included)."""

    def __init__(self) -> None:
        self.cache: dict[str, tuple[int, frozenset[int]]] = {}
        self.seen: set[int] = set()

    def __call__(self, code: str | None) -> int:
        if not code:
            self.seen.add(0)
            return 0
        hit = self.cache.get(code)
        if hit is None:
            try:
                st = frozenset(decode_states(code))
            except PaintError:
                st = frozenset({0})
            painted = st - {0}
            hit = (min(painted) if painted else 0, st or frozenset({0}))
            if len(self.cache) < 4096:
                self.cache[code] = hit
        self.seen |= hit[1]
        return hit[0]


MAX_PAINT_TRIS = 400_000   # extra triangles one mesh may gain from paint regions; past it faces stay one colour


def _expand_painted(verts: array, tris: array, col: array, repl: dict) -> None:
    """Swap each painted face for its regions: the first stays at the face's index (volume ranges hold),
    the rest are appended. Region corners become new vertices."""
    nv = len(verts) // 3
    for i, leaves in repl.items():
        for k, (corners, st) in enumerate(leaves):
            ids = []
            for pt in corners:
                verts.extend(pt)
                ids.append(nv)
                nv += 1
            if k == 0:
                tris[3 * i:3 * i + 3] = array("q", ids)
                col[i] = min(255, st)
            else:
                tris.extend(ids)
                col.append(min(255, st))


# Bulk reading of <vertices>/<triangles> blocks: one regex pass and numpy instead of an XML element per vertex
# (a big 3MF has millions). A block whose elements the patterns do not all match goes to the XML parser instead.
_BLOCK_OPEN = re.compile(rb"<(vertices|triangles)(?=[\s>/])")
# The usual layout, turned into bare numbers by one substitution and parsed by numpy in one call (no Python object
# per element). An element the pattern does not match is left as markup, and then the block is not plain.
_NUM = rb'([-+0-9.eE]+)'
_PLAIN_VERTEX = re.compile(rb'<vertex x="' + _NUM + rb'" y="' + _NUM + rb'" z="' + _NUM + rb'" ?/>')
# Triangles: the corners come first; other attributes (paint, Bambu's face_property) are dropped here.
_PLAIN_TRIANGLE = re.compile(rb'<triangle v1="(\d+)" v2="(\d+)" v3="(\d+)"(?:\s+(?!v[123]=")[\w:.-]+="[^"]*")*\s*/>')
_PAINT_COLOR = re.compile(rb'\spaint_color="([^"]*)"')
_MMU_SEGMENTATION = re.compile(rb'\s[\w.-]+:mmu_segmentation="([^"]*)"')


def _plain_numbers(body: bytes, pattern: re.Pattern, dtype, n: int) -> np.ndarray | None:
    """The numbers of a block whose every element is in the usual layout, or None."""
    bare = pattern.sub(rb" \1 \2 \3 ", body)
    if b"<" in bare:
        return None
    try:
        out = np.array(bare.split(), dtype=dtype)
    except ValueError:      # e.g. "1.2.3": let the XML parser decide
        return None
    return out if out.size == n else None


def _paint_code(element: bytes) -> str | None:
    """A triangle element's paint code, chosen as the element reader does: paint_color, else mmu_segmentation."""
    if b"paint_color" not in element and b"mmu_segmentation" not in element:
        return None
    for pattern in (_PAINT_COLOR, _MMU_SEGMENTATION):
        m = pattern.search(element)
        if m and m.group(1):
            return m.group(1).decode()
    return None


class _MeshScan:
    """The state of one model file's scan; `event` takes XML events, `vertices`/`triangles` take raw blocks."""

    def __init__(self) -> None:
        self.objs: dict[str, _Obj] = {}
        self.items: list[tuple[str, list[float]]] = []
        self.cur: _Obj | None = None
        self.verts = self.tris = self.col = None
        self.paint = _Painter()
        self.repl: dict = {}
        self.grown = 0

    def _triangle(self, code: str | None) -> None:
        """Colour of the triangle just added to `tris`, and its paint regions if it is a split root."""
        self.col.append(min(255, self.paint(code)))
        if code and self.grown < MAX_PAINT_TRIS and int(code.strip()[-1], 16) & 3:   # a split root: the face holds regions
            self._split(len(self.col) - 1, code)

    def _split(self, face: int, code: str) -> None:
        """Record the paint regions of split-root face `face`, while the mesh may still grow."""
        if self.grown >= MAX_PAINT_TRIS:
            return
        verts = self.verts
        a, b, c = self.tris[3 * face:3 * face + 3]
        try:
            leaves = split_leaves(code, verts[3 * a:3 * a + 3], verts[3 * b:3 * b + 3], verts[3 * c:3 * c + 3])
        except (PaintError, ValueError, IndexError):
            leaves = []
        if len(leaves) > 1:
            self.repl[face] = leaves
            self.grown += len(leaves) - 1

    def event(self, ev: str, el) -> None:
        tag = _local(el.tag)
        if ev == "start":
            if tag == "object":
                self.cur = self.objs.setdefault(el.get("id", ""), _Obj(el.get("id", "")))
                self.cur.name = el.get("name")
            elif tag == "mesh" and self.cur is not None:
                self.verts, self.tris, self.col = array("d"), array("q"), array("B")
                self.paint.seen = set()
                self.repl, self.grown = {}, 0
            return
        if tag == "vertex" and self.verts is not None:
            self.verts.extend((float(el.get("x")), float(el.get("y")), float(el.get("z"))))
        elif tag == "triangle" and self.tris is not None:
            self.tris.extend((int(el.get("v1")), int(el.get("v2")), int(el.get("v3"))))
            self._triangle(el.get("paint_color") or el.get(MMU_ATTR) or el.get("slic3rpe:mmu_segmentation"))
        elif tag == "component" and self.cur is not None:
            path = el.get(PROD_PATH)
            self.cur.components.append((path.lstrip("/") if path else None, el.get("objectid", ""),
                                        _mat(el.get("transform"))))
        elif tag == "mesh" and self.cur is not None and self.verts is not None:
            if self.repl:
                _expand_painted(self.verts, self.tris, self.col, self.repl)
            self.cur.mesh = _Mesh(np.frombuffer(self.verts, dtype=np.float64).reshape(-1, 3),
                                  np.frombuffer(self.tris, dtype=np.int64).reshape(-1, 3),
                                  np.frombuffer(self.col, dtype=np.uint8), frozenset(self.paint.seen))
            self.verts = self.tris = self.col = None
        elif tag == "object":
            self.cur = None
        elif tag == "item":
            self.items.append((el.get("objectid", ""), _mat(el.get("transform"))))
        el.clear()

    def vertices(self, body: bytes) -> bool:
        """Add a run of whole <vertex/> elements; False (nothing added) when they are not all plain."""
        if self.verts is None:
            return False
        plain = _plain_numbers(body, _PLAIN_VERTEX, np.float64, 3 * body.count(b"<vertex"))
        if plain is None:
            return False
        self.verts.frombytes(plain.tobytes())
        return True

    def triangles(self, body: bytes) -> bool:
        """Add a run of whole <triangle/> elements; False (nothing added) when they are not all plain.
        Each distinct paint code is coloured once; only faces whose paint is split into regions are cut."""
        if self.tris is None:
            return False
        n = body.count(b"<triangle")
        corners = _plain_numbers(body, _PLAIN_TRIANGLE, np.int64, 3 * n)
        if corners is None:
            return False
        base = len(self.col)
        self.tris.frombytes(corners.tobytes())
        if b"paint_color" not in body and b"mmu_segmentation" not in body:
            self.col.frombytes(bytes(n))
            if n:
                self.paint.seen.add(0)
            return True
        codes = [_paint_code(e) for e in body.split(b"<triangle")[1:]]
        colour = {c: min(255, self.paint(c)) for c in dict.fromkeys(codes)}
        self.col.frombytes(bytes(map(colour.__getitem__, codes)))
        roots = {c for c in colour if c and int(c.strip()[-1], 16) & 3}
        if roots:
            for i in [i for i, c in enumerate(codes) if c in roots]:
                self._split(base + i, codes[i])
        return True


def _scan(z: zipfile.ZipFile, name: str, fast: bool = True, chunk: int = 1 << 22
          ) -> tuple[dict[str, _Obj], list[tuple[str, list[float]]]]:
    """Stream one model file: objects (components or mesh arrays) and build items.
    `fast` reads vertex and triangle blocks in bulk; `chunk` is the read size (small in tests, to cross boundaries)."""
    scan = _MeshScan()
    parser = ET.XMLPullParser(events=("start", "end"))

    def feed(data: bytes) -> None:
        if data:
            parser.feed(data)
        for ev, el in parser.read_events():
            scan.event(ev, el)

    try:
        with z.open(name) as f:
            buf, inside, eof = b"", None, False

            def more() -> None:
                nonlocal buf, eof
                data = f.read(chunk)
                eof = not data
                buf += data

            while True:
                if not fast:
                    more()
                    feed(buf)
                    buf = b""
                    if eof:
                        break
                    continue
                if inside is None:          # outside a block: pass XML through up to the next block's open tag
                    m = _BLOCK_OPEN.search(buf)
                    end = buf.find(b">", m.end()) if m else -1
                    if m and end >= 0:
                        feed(buf[:end + 1])
                        inside = None if buf[end - 1:end] == b"/" else m.group(1)
                        buf = buf[end + 1:]
                        continue
                    if eof:
                        feed(buf)
                        buf = b""
                        break
                    start = m.start() if m else max(0, len(buf) - 16)   # keep what may be a tag cut in two
                    feed(buf[:start])
                    buf = buf[start:]
                    more()
                    continue
                close = b"</" + inside + b">"   # inside a block: whole elements up to its close tag
                k = buf.find(close)
                if k < 0 and len(buf) < chunk and not eof:
                    more()
                    continue
                cut = k if k >= 0 else buf.rfind(b">") + 1
                if k < 0 and cut <= 0:
                    if eof:
                        break           # truncated: the parser reports it
                    more()
                    continue
                body, buf = buf[:cut], buf[cut:]
                reader = scan.vertices if inside == b"vertices" else scan.triangles
                if body.strip() and not reader(body):
                    feed(body)
                if k >= 0:
                    feed(close)
                    buf = buf[len(close):]
                    inside = None
            feed(buf)
            parser.close()
            for ev, el in parser.read_events():
                scan.event(ev, el)
    except (ET.ParseError, KeyError, zipfile.BadZipFile, TypeError, ValueError) as e:
        raise ThreeMFError(f"cannot read {name}: {e}") from e
    return scan.objs, scan.items


@dataclass
class _Settings:
    names: dict[str, str] = field(default_factory=dict)
    extruder: dict[str, int] = field(default_factory=dict)
    parts: dict[str, dict[str, tuple[str, int]]] = field(default_factory=dict)   # obj -> id -> (subtype, extruder)
    plates: dict[int, list[tuple[str, int]]] = field(default_factory=dict)       # plate -> (object, instance)
    part_names: dict[tuple[str, str], str] = field(default_factory=dict)         # (obj, id) -> name
    volumes: dict[str, list[tuple[int, int, int]]] = field(default_factory=dict)  # Prusa: obj -> (first tri, last tri, extruder)


def _intval(v, default=0) -> int:
    try:
        return int(v) if v not in (None, "") else default
    except ValueError:
        return default


def _read_prusa_settings(z: zipfile.ZipFile, s: _Settings) -> None:
    """Object and volume extruders (and names) from PrusaSlicer's Slic3r_PE_model.config, as threemf.py reads them."""
    try:
        root = ET.fromstring(z.read("Metadata/Slic3r_PE_model.config"))
    except ET.ParseError as e:
        raise ThreeMFError(f"Slic3r_PE_model.config: {e}") from e

    def md(el):
        return {m.get("key"): m.get("value", "") for m in el.findall("metadata") if m.get("key")}

    for ob in root.findall("object"):
        oid, m = ob.get("id", ""), md(ob)
        if m.get("name"):
            s.names[oid] = m["name"]
        s.extruder[oid] = _intval(m.get("extruder"), 1) or 1
        s.volumes[oid] = [(_intval(v.get("firstid")), _intval(v.get("lastid"), -1), _intval(md(v).get("extruder")))
                          for v in ob.findall("volume")]


def _read_settings(z: zipfile.ZipFile) -> _Settings:
    s = _Settings()
    names = z.namelist()
    if "Metadata/model_settings.config" not in names:
        if "Metadata/Slic3r_PE_model.config" in names:
            _read_prusa_settings(z, s)
        return s
    try:
        root = ET.fromstring(z.read("Metadata/model_settings.config"))
    except ET.ParseError as e:
        raise ThreeMFError(f"model_settings.config: {e}") from e

    def md(el):
        return {m.get("key"): m.get("value", "") for m in el.findall("metadata") if m.get("key")}

    for ob in root.findall("object"):
        oid, m = ob.get("id", ""), md(ob)
        if m.get("name"):
            s.names[oid] = m["name"]
        s.extruder[oid] = _intval(m.get("extruder"), 1) or 1
        s.parts[oid] = {p.get("id", ""): (p.get("subtype", "normal_part"), _intval(md(p).get("extruder")))
                        for p in ob.findall("part")}
        s.part_names.update({(oid, p.get("id", "")): md(p).get("name", "") for p in ob.findall("part")})
    for pl in root.findall("plate"):
        m = md(pl)
        idx = _intval(m.get("plater_id"), len(s.plates) + 1)
        inst = []
        for mi in pl.findall("model_instance"):
            mm = md(mi)
            if mm.get("object_id") is not None:
                inst.append((mm["object_id"], _intval(mm.get("instance_id"), 0)))
        s.plates[idx] = inst
    return s


class _Model:
    """One 3MF, loaded lazily: root objects and items now, component meshes when asked."""

    def __init__(self, source: Path) -> None:
        self.z = zipfile.ZipFile(source)
        self.root = root_model_path(self.z)
        self.files: dict[str, dict[str, _Obj]] = {}
        self.files[self.root], self.items = _scan(self.z, self.root)
        self.settings = _read_settings(self.z)
        self._flat: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, set[int]]] = {}

    def close(self) -> None:
        self.z.close()
        self.files.clear()
        self._flat.clear()

    def _obj(self, path: str | None, oid: str) -> _Obj | None:
        f = path or self.root
        if f not in self.files:
            self.files[f] = _scan(self.z, f)[0] if f in self.z.namelist() else {}
        return self.files[f].get(oid)

    def _states_of(self, path: str | None, oid: str, depth: int = 0) -> set[int]:
        """Every paint state of one object, components included (0 = unpainted somewhere)."""
        o = self._obj(path, oid)
        if o is None or depth > 8:
            return set()
        if o.mesh is not None:
            return set(o.mesh.states)
        out: set[int] = set()
        for cpath, cid, _ in o.components:
            out |= self._states_of(cpath or path, cid, depth + 1)
        return out

    def _mesh_of(self, path: str | None, oid: str, depth: int = 0):
        """(verts, tris, col) of one object, components flattened (transforms baked in)."""
        o = self._obj(path, oid)
        if o is None or depth > 8:
            return None
        if o.mesh is not None:
            return o.mesh.verts, o.mesh.tris, o.mesh.col
        vs, ts, cs, base = [], [], [], 0
        for cpath, cid, ctr in o.components:
            sub = self._mesh_of(cpath or path, cid, depth + 1)
            if sub is None:
                continue
            v, t, c = sub
            vs.append(_apply(ctr, v))
            ts.append(t + base)
            cs.append(c)
            base += len(v)
        if not vs:
            return None
        return np.concatenate(vs), np.concatenate(ts), np.concatenate(cs)

    def object_mesh(self, oid: str):
        """Root object `oid` flattened without modifier parts: (verts, tris, col, colours used)."""
        if oid in self._flat:
            return self._flat[oid]
        ro = self.files[self.root].get(oid)
        own = self.settings.extruder.get(oid, 1)
        parts = self.settings.parts.get(oid, {})
        vs, ts, cs, base, used = [], [], [], 0, set()
        if ro is not None and ro.mesh is not None:
            comps = [(None, None, list(IDENT12))]
        else:
            comps = ro.components if ro is not None else []
        for cpath, cid, ctr in comps:
            if cid is None:
                v, t, c = ro.mesh.verts, ro.mesh.tris, ro.mesh.col
                states = set(ro.mesh.states)
                cbase = own
                vols = {e for _, _, e in self.settings.volumes.get(oid, [])} - {0}
            else:
                vols = set()
                subtype, ext = parts.get(cid, ("normal_part", 0))
                if subtype in MODIFIER_SUBTYPES:
                    continue
                sub = self._mesh_of(cpath, cid)
                if sub is None:
                    continue
                v, t, c = sub
                v = _apply(ctr, v)
                states = self._states_of(cpath, cid)
                cbase = ext or own
            c = c.copy()
            unpainted = 0 in states or bool((c == 0).any()) or not len(c)
            used |= {int(s) for s in states if s} | {int(s) for s in np.unique(c) if s} | ((vols or {cbase}) if unpainted else set())
            if cid is None and vols:   # Prusa volumes: unpainted triangles take their volume's extruder
                for first, last, e in self.settings.volumes[oid]:
                    if e:
                        seg = c[first:last + 1]
                        seg[seg == 0] = min(255, e)
            elif cbase != own:
                c[c == 0] = min(255, cbase)
            vs.append(v)
            ts.append(t + base)
            cs.append(c)
            base += len(v)
        if vs:
            v, t, c = np.concatenate(vs), np.concatenate(ts), np.concatenate(cs)
        else:
            v, t, c = np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64), np.zeros(0, dtype=np.uint8)
        res = (v, t, c, used)
        self._flat[oid] = res
        return res

    def mesh_faces(self, oid: str) -> list[tuple[str, int]]:
        """(id inside the object, number of triangles) of each mesh `object_mesh` joins, in its order; "" is the object itself."""
        ro = self.files[self.root].get(oid)
        if ro is None or ro.mesh is not None:
            return [("", len(ro.mesh.tris))] if ro else []
        kinds = self.settings.parts.get(oid, {})
        subs = [(cid, self._mesh_of(path, cid)) for path, cid, _ in ro.components if kinds.get(cid, ("normal_part", 0))[0] not in MODIFIER_SUBTYPES]
        return [(cid, len(sub[1])) for cid, sub in subs if sub is not None]

    def name_of(self, oid: str) -> str:
        ro = self.files[self.root].get(oid)
        return self.settings.names.get(oid) or (ro.name if ro and ro.name else None) or f"Object {oid}"


# ---------------------------------------------------------------- STL

def _read_stl(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """(verts, tris) of a binary or ASCII STL, unwelded."""
    data = path.read_bytes()
    if len(data) >= 84:
        n = struct.unpack_from("<I", data, 80)[0]
        if len(data) == 84 + 50 * n:
            rec = np.frombuffer(data, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]),
                                count=n, offset=84)
            return rec["v"].reshape(-1, 3).astype(np.float64), np.arange(3 * n, dtype=np.int64).reshape(-1, 3)
    pts = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)
    if not pts or len(pts) % 3:
        raise ThreeMFError(f"{path.name}: not a readable STL")
    v = np.array(pts, dtype=np.float64)
    return v, np.arange(len(v), dtype=np.int64).reshape(-1, 3)


def _stl_pose(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """(verts, tris) of an STL as the editor shows it: centred on the 256 mm bed, lowest vertex at z 0."""
    v, t = _read_stl(path)
    lo, hi = v.min(axis=0), v.max(axis=0)
    return v - np.array([(lo[0] + hi[0]) / 2 - 128.0, (lo[1] + hi[1]) / 2 - 128.0, lo[2]]), t


def stl_size(stl: Path) -> list[float]:
    v, _ = _stl_pose(Path(stl))
    return [float(x) for x in v.max(axis=0) - v.min(axis=0)]


def stl_to_3mf(stl: Path, dest: Path) -> Path:
    """One-object 3MF of an STL in the editor's pose (an identity build item), so an edited STL slices
    through the same extract/apply path as a 3MF (the phone's transform is relative to this pose)."""
    v, t = _stl_pose(Path(stl))
    key = np.round(v, 5)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)   # weld, so the mesh is closed
    tri = inv.reshape(-1)[t]
    tri = tri[(tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 0] != tri[:, 2])]
    verts = "".join(f'<vertex x="{x:.5f}" y="{y:.5f}" z="{z:.5f}"/>' for x, y, z in uniq)
    tris = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in tri)
    ns = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
    model = (f'<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xmlns="{ns}">'
             f'<metadata name="Application">BambuStudio-02.00.00.00</metadata><resources>'
             f'<object id="1" name={quoteattr(Path(stl).stem)} type="model"><mesh><vertices>{verts}</vertices>'
             f'<triangles>{tris}</triangles></mesh></object></resources><build><item objectid="1"/></build></model>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    ctypes = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
    dest = Path(dest)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ctypes)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", model)
        # without a plate entry the CLI ignores the build item's transform and centres the part
        z.writestr("Metadata/model_settings.config",
                   '<?xml version="1.0" encoding="UTF-8"?><config><object id="1">'
                   f'<metadata key="name" value={quoteattr(Path(stl).stem)}/></object><plate>'
                   '<metadata key="plater_id" value="1"/><model_instance><metadata key="object_id" value="1"/>'
                   '<metadata key="instance_id" value="0"/></model_instance></plate></config>')
    return dest


# ---------------------------------------------------------------- plate contents

@dataclass
class _Entry:
    info: PartInfo
    key: str            # mesh identity (object id) - instances share one simplified mesh
    mesh: tuple         # (verts, tris, col)


def _bbox(verts: np.ndarray, m: list[float], origin: tuple[float, float]) -> list[float]:
    if not len(verts):
        return [0.0] * 6
    w = _apply(m, verts)
    lo, hi = w.min(axis=0), w.max(axis=0)
    return [round(float(v), 3) for v in (lo[0] - origin[0], lo[1] - origin[1], lo[2],
                                          hi[0] - origin[0], hi[1] - origin[1], hi[2])]


def _plate_entries(source: Path, info: ModelInfo, plate: int, model: _Model | None) -> tuple[list[_Entry], tuple[float, float]]:
    info.plate(plate)   # unknown plate -> ThreeMFError
    if source.suffix.lower() == ".stl":
        v, t = _stl_pose(source)
        p = PartInfo("1#0", "1", info.plates[0].objects[0] if info.plates[0].objects else source.stem,
                     [1], _to4(list(IDENT12)), _bbox(v, IDENT12, (0.0, 0.0)), len(t))
        return [_Entry(p, "1", (v, t, np.zeros(len(t), dtype=np.uint8)))], (0.0, 0.0)

    own = model is None
    model = model or _Model(source)
    try:
        origin = plate_origin(model.z, info, plate)
        want = model.settings.plates.get(plate)
        seen: dict[str, int] = {}
        entries = []
        for oid, m in model.items:
            k = seen.get(oid, 0)
            seen[oid] = k + 1
            if want is not None and (oid, k) not in want:
                continue
            v, t, c, used = model.object_mesh(oid)
            if not len(t):
                continue
            colours = sorted(used) if info.colours_known else [1]
            p = PartInfo(f"{oid}#{k}", oid, model.name_of(oid), colours or [1], _to4(_shift(m, origin)),
                         _bbox(v, m, origin), int(len(t)))
            entries.append(_Entry(p, oid, (v, t, c)))
        return entries, origin
    finally:
        if own:
            model.close()


MULTICOLOUR = "multicolour models cannot be combined yet"


@dataclass
class FlatModel:
    """A whole plate-1 of a model as one rigid mesh: centred on its footprint, lowest point at z 0."""
    name: str
    verts: np.ndarray    # (n, 3)
    tris: np.ndarray     # (m, 3)
    col: np.ndarray      # (m,) uint8
    entry: _Entry        # for the display file: the part as it stands at the bed centre
    offset: tuple[float, float, float] = (0.0, 0.0, 0.0)   # taken off the plate's positions to centre it


@dataclass
class MarkedPiece:
    """One mesh of a plate with support marks, for a part of its own: the file's own triangles, so the marks still fit them."""
    subtype: str         # normal_part, support_blocker or support_enforcer
    mesh: bytes          # <mesh> XML with nothing but corners, paint_supports and paint_seam on the triangles
    transform: list[float]   # 12 numbers, to the frame of `FlatModel.verts`
    part: str = ""      # the id of the plate's part (`PartInfo.id`) it belongs to
    mesh_id: str = ""    # its id inside the object ("" when the object is the mesh)
    name: str = ""
    settings: dict = field(default_factory=dict)   # its own settings, by id (joined.py)

    def without_support_paint(self) -> bytes:
        return re.sub(rb'\spaint_supports="[^"]*"', b"", self.mesh)

    def seams(self) -> list[str | None]:
        """Each triangle's seam paint code or None."""
        return [e.get("paint_seam") or None for e in ET.fromstring(self.mesh)[1]]

    def arrays(self) -> tuple[np.ndarray, np.ndarray, list[str | None]]:
        """(corners as in the file, triangles, each triangle's support paint code or None)."""
        verts, tris = ET.fromstring(self.mesh)
        return (np.array([[float(e.get(k)) for k in "xyz"] for e in verts]).reshape(-1, 3),
                np.array([[int(e.get(k)) for k in ("v1", "v2", "v3")] for e in tris], dtype=np.int64).reshape(-1, 3),
                [e.get("paint_supports") or None for e in tris])


_OBJECT_ID = re.compile(rb'\sid="([^"]*)"')
_MESH = re.compile(rb"<vertices\b.*?</triangles>", re.S)
_OTHER_ATTR = re.compile(rb'\s(?!v[123]=|paint_supports=|paint_seam=)[\w.:-]+="[^"]*"')


def _mesh_xml(z: zipfile.ZipFile, path: str) -> dict[str, bytes]:
    """Object id -> its mesh as `MarkedPiece.mesh`, for every object of a model file."""
    out = {}
    for block in re.split(rb"<object(?=\s)", z.read(path))[1:]:
        oid, m = _OBJECT_ID.search(block[:block.find(b">")]), _MESH.search(block)
        if oid and m:
            verts, tris = m.group(0).split(b"</vertices>", 1)
            out[oid.group(1).decode()] = (b"<mesh>" + verts + b"</vertices>"
                                          + _OTHER_ATTR.sub(b"", tris.replace(b"slic3rpe:custom_supports=", b"paint_supports=")
                                                              .replace(b"slic3rpe:custom_seam=", b"paint_seam=")) + b"</mesh>")
    return out


def marked_pieces(source: Path, info: ModelInfo, plate: int, offset: tuple[float, float, float], every: bool = False) -> list[MarkedPiece]:
    """The meshes of a plate that has support marks, blocker and enforcer parts included; [] for a plate without marks.
    `every`: whether it has marks or not, and with its modifiers. `offset` is `FlatModel.offset`. (Joining them into one mesh, as for other plates, would lose the marks.)"""
    source = Path(source)
    if source.suffix.lower() != ".3mf":
        return []
    model = _Model(source)
    try:
        origin = plate_origin(model.z, info, plate)
        want = model.settings.plates.get(plate)
        files: dict[str, dict[str, bytes]] = {}
        out: list[MarkedPiece] = []

        def leaves(path: str, oid: str, m: list[float], subtype: str, depth: int = 0) -> None:
            o = model._obj(path, oid)
            if o is None or depth > 8:
                return
            if o.mesh is None:
                for cpath, cid, ctr in o.components:
                    leaves(cpath or path, cid, _compose(ctr, m), subtype, depth + 1)
                return
            if path not in files:
                files[path] = _mesh_xml(model.z, path)
            if oid in files[path] and len(o.mesh.tris):
                out.append(MarkedPiece(subtype, files[path][oid], m, part, mesh_id, model.settings.part_names.get((part.split("#")[0], mesh_id), "")))

        seen: dict[str, int] = {}
        part = mesh_id = ""
        for oid, item in model.items:
            k = seen.get(oid, 0)
            seen[oid] = k + 1
            if want is not None and (oid, k) not in want:
                continue
            part = f"{oid}#{k}"
            place = _shift(item, origin)
            place = [*place[:9], *(place[9 + i] - offset[i] for i in range(3))]
            ro = model.files[model.root].get(oid)
            if ro is None:
                continue
            if ro.mesh is not None:
                mesh_id = ""
                leaves(model.root, oid, place, "normal_part")
            for cpath, cid, ctr in ro.components:
                subtype = model.settings.parts.get(oid, {}).get(cid, ("normal_part", 0))[0]
                mesh_id = cid
                if subtype in SUPPORT_SUBTYPES or subtype not in MODIFIER_SUBTYPES or (every and subtype == "modifier_part"):
                    leaves(cpath or model.root, cid, _compose(ctr, place), subtype)
        marked = any(p.subtype in SUPPORT_SUBTYPES or b"paint_supports=" in p.mesh for p in out)
        return out if marked or every else []
    finally:
        model.close()


def _joined(entries: list[_Entry]) -> tuple[np.ndarray, np.ndarray]:
    """The parts, each where it stands on the plate, as one mesh (empty when there is nothing to print)."""
    vs, ts, base = [], [], 0
    for e in entries:
        v, t, _c = e.mesh
        if not len(t):
            continue
        m = e.info.transform
        m12 = [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10], m[12], m[13], m[14]]
        vs.append(_apply(m12, v))
        ts.append(t + base)
        base += len(v)
    if not ts:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)
    return np.concatenate(vs), np.concatenate(ts)


def draw_3mf(source: Path, info_json: dict, dest: Path, plate: int = 1) -> bool:
    """Draw a plate's picture from its mesh, for a 3MF that carries none. Never replaces one that is there."""
    from .thumb import render_mesh
    entries, _origin = _plate_entries(Path(source), ModelInfo.from_json(info_json), plate, None)
    png = render_mesh(*_joined(entries))
    dest = Path(dest)
    if not png or dest.is_file():
        return dest.is_file()
    dest.write_bytes(png)
    return True


def flatten_model(source: Path, info: ModelInfo, name: str | None = None, plate: int | None = None, only: str | None = None,
                  cache: dict | None = None) -> FlatModel:
    """One plate (default the first) of a single-colour STL/3MF as one mesh (ValueError for a multicolour plate or one with nothing to print).
    `only`: just this part of the plate; `cache`: kept between calls for the same files, so each is read once."""
    source = Path(source)
    pl = info.plate(plate) if plate is not None else info.plates[0]
    cache = {} if cache is None else cache
    if (source, pl.index) not in cache:
        cache[source, pl.index] = _plate_entries(source, info, pl.index, None)[0]
    entries = [e for e in cache[source, pl.index] if only is None or e.info.id == only]
    if len({c for e in entries for c in e.info.colours}) > 1 or len(pl.colours) > 1:
        raise ValueError(MULTICOLOUR)
    verts, tris = _joined(entries)
    if not len(tris):
        raise ValueError("this model has nothing to print on its first plate")
    lo, hi = verts.min(axis=0), verts.max(axis=0)
    offset = (float(lo[0] + hi[0]) / 2, float(lo[1] + hi[1]) / 2, float(lo[2]))
    verts = verts - np.array(offset)
    label = name or (entries[0].info.name if len(entries) == 1 else source.stem)
    size = hi - lo
    pose = list(IDENT12)
    pose[9], pose[10] = 128.0, 128.0
    pi = PartInfo("+", "+", label, [1], _to4(pose), [round(128 - size[0] / 2, 3), round(128 - size[1] / 2, 3), 0.0,
                                                     round(128 + size[0] / 2, 3), round(128 + size[1] / 2, 3), round(float(size[2]), 3)], int(len(tris)))
    col = np.zeros(len(tris), dtype=np.uint8)
    return FlatModel(label, verts, tris, col, _Entry(pi, "+", (verts, tris, col)), offset)


def write_flat_file(source: Path, info: ModelInfo, dest: Path, name: str | None = None, budget: int = BUDGET,
                    support_marks: bool = False, extra: dict | None = None) -> PartInfo:
    """Display file (same layout as a plate's parts file) with the one part of `flatten_model`. `support_marks` tells the phone it has some;
    `extra` goes into its header as well."""
    flat = flatten_model(source, info, name)
    _write_entries([flat.entry], (0.0, 0.0), Path(dest), budget, {**({"support_marks": True} if support_marks else {}), **(extra or {})})
    return flat.entry.info


SUPPORT_HERE, NO_SUPPORT = 1, 2      # states in a paint code
MARK_BOXES = {"support_enforcer": 3, "support_blocker": 4}
_WHOLE = {"4": SUPPORT_HERE, "8": NO_SUPPORT}


def _marked_faces(piece: MarkedPiece) -> tuple[np.ndarray, np.ndarray]:
    """(corners (n, 3, 3) as in the file, state (n,)) of what the designer marked in one mesh."""
    verts, tris, codes = piece.arrays()
    if piece.subtype in MARK_BOXES:
        return verts[tris], np.full(len(tris), MARK_BOXES[piece.subtype], dtype=np.uint8)
    whole = [i for i, c in enumerate(codes) if c in _WHOLE]
    faces, states = [verts[tris[whole]]], [_WHOLE[codes[i]] for i in whole]
    cut = []
    for i, c in enumerate(codes):
        if c and c not in _WHOLE:
            try:
                leaves = split_leaves(c, *verts[tris[i]].tolist())
            except (PaintError, ValueError, IndexError):
                continue
            for corners, state in leaves:
                if state in (SUPPORT_HERE, NO_SUPPORT):
                    cut.append(corners)
                    states.append(state)
    if cut:
        faces.append(np.array(cut, dtype=np.float64).reshape(-1, 3, 3))
    return np.concatenate(faces), np.array(states, dtype=np.uint8)


def write_marks_file(source: Path, info: ModelInfo, plate: int, dest: Path, flat: bool = False, budget: int = BUDGET) -> bool:
    """The designer's support marks of a plate, to draw over its parts: a display file like the plate's own with only the marked
    faces, whose colours are 1 = support here, 2 = no support here, 3 and 4 = the same as enforcer and blocker boxes.
    `flat`: to fit `write_flat_file` instead. False (nothing written) when there are none."""
    if flat:
        f = flatten_model(source, info, plate=plate)
        places, offset = {"": f.entry.info}, f.offset
    else:
        places, offset = {p.id: p for p in plate_parts(source, info, plate)[0]}, (0.0, 0.0, 0.0)
    found: dict[str, list[tuple[np.ndarray, np.ndarray]]] = {}
    for piece in marked_pieces(source, info, plate, offset):
        key = "" if flat else piece.part
        corners, states = _marked_faces(piece)
        if key in places and len(states):
            pts = _apply(piece.transform, corners.reshape(-1, 3))
            if not flat:   # back from the plate to the part's own frame, so the marks move with it
                m = np.array(places[key].transform).reshape(4, 4)
                pts = (pts - m[3, :3]) @ np.linalg.inv(m[:3, :3])
            found.setdefault(key, []).append((pts, states))
    if not found:
        return False
    entries = []
    for key, got in found.items():
        pts, states = np.concatenate([p for p, _ in got]), np.concatenate([s for _, s in got])
        entries.append(_Entry(places[key], key, (pts, np.arange(len(pts)).reshape(-1, 3), states)))
    _write_entries(entries, (0.0, 0.0), Path(dest), budget)
    return True


def _shift(m: list[float], origin: tuple[float, float]) -> list[float]:
    out = list(m)
    out[9] -= origin[0]
    out[10] -= origin[1]
    return out


def plate_parts(source: Path, info: ModelInfo, plate: int) -> tuple[list[PartInfo], tuple[float, float]]:
    """Parts of one plate (modifier volumes excluded) and the plate origin x/y in file world space."""
    entries, origin = _plate_entries(Path(source), info, plate, None)
    return [e.info for e in entries], origin


# ---------------------------------------------------------------- simplification

def _cluster(verts: np.ndarray, tris: np.ndarray, cell: float, lo: np.ndarray):
    """Vertex clustering on a grid of `cell`: (new verts, kept triangle mask, remapped kept tris)."""
    g = np.floor((verts - lo) / cell).astype(np.int64)
    dims = g.max(axis=0) + 1
    key = (g[:, 0] * dims[1] + g[:, 1]) * dims[2] + g[:, 2]
    uniq, inv = np.unique(key, return_inverse=True)
    cnt = np.bincount(inv, minlength=len(uniq)).astype(np.float64)
    nv = np.stack([np.bincount(inv, weights=verts[:, i], minlength=len(uniq)) / cnt for i in range(3)], axis=1)
    nt = inv[tris]
    keep = (nt[:, 0] != nt[:, 1]) & (nt[:, 1] != nt[:, 2]) & (nt[:, 0] != nt[:, 2])
    return nv, keep, nt[keep]


def simplify(verts: np.ndarray, tris: np.ndarray, col: np.ndarray, target: int):
    """At most `target` triangles: (positions (k, 3, 3) float32, colours (k,) uint8)."""
    if len(tris) <= target:
        return verts[tris].astype(np.float32), col.copy()
    target = max(target, 4)
    lo = verts.min(axis=0)
    extent = float(max((verts.max(axis=0) - lo).max(), 1e-6))
    cell = extent / math.sqrt(target / 6.0)
    best = None
    for _ in range(12):
        nv, keep, nt = _cluster(verts, tris, cell, lo)
        k = len(nt)
        if k <= target:
            best = (nv, keep, nt)
            if k >= 0.8 * target:
                break
        cell *= math.sqrt(max(k, 1) / target) * (1.03 if k > target else 1.0)
    while best is None:   # still too fine: coarsen until it fits
        cell *= 1.4
        nv, keep, nt = _cluster(verts, tris, cell, lo)
        if len(nt) <= target:
            best = (nv, keep, nt)
        elif cell > extent * 4:   # degenerate geometry: hard cut
            idx = np.flatnonzero(keep)[:target]
            keep = np.zeros(len(keep), dtype=bool)
            keep[idx] = True
            best = (nv, keep, nt[:target])
    nv, keep, nt = best
    return nv[nt].astype(np.float32), col[keep][: len(nt)].copy()


# ---------------------------------------------------------------- file

def _write_entries(entries: list[_Entry], origin: tuple[float, float], dest: Path, budget: int, extra: dict | None = None) -> None:
    total_orig: dict[str, int] = {}
    for e in entries:
        total_orig.setdefault(e.key, len(e.mesh[1]))
    denom = max(1, sum(total_orig.values()))
    pos_chunks, col_chunks = [], []
    placed: dict[str, tuple[int, int]] = {}
    start = 0
    parts = []
    for e in entries:
        if e.key not in placed:
            share = max(4, int(budget * total_orig[e.key] / denom)) if denom > budget else total_orig[e.key]
            p, c = simplify(e.mesh[0], e.mesh[1], e.mesh[2], min(share, budget))
            placed[e.key] = (start, len(p))
            start += len(p)
            pos_chunks.append(p.reshape(-1, 9))
            col_chunks.append(c)
        off, cnt = placed[e.key]
        parts.append({**asdict(e.info), "offset": off, "count": cnt})
    head = json.dumps({"version": 1, "origin": [round(origin[0], 4), round(origin[1], 4)], "parts": parts, **(extra or {})},
                      separators=(",", ":")).encode()
    pad = (-(4 + len(head))) % 4
    pos = np.concatenate(pos_chunks) if pos_chunks else np.zeros((0, 9), np.float32)
    col = np.concatenate(col_chunks) if col_chunks else np.zeros(0, np.uint8)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    with gzip.GzipFile(tmp, "wb", compresslevel=3, mtime=0) as f:
        f.write(struct.pack("<I", len(head)) + head + b"\0" * pad)
        f.write(np.ascontiguousarray(pos, dtype="<f4").tobytes())
        f.write(np.ascontiguousarray(col, dtype=np.uint8).tobytes())
    tmp.replace(dest)


def write_parts_file(source: Path, info: ModelInfo, plate: int, dest: Path,
                     budget: int = BUDGET) -> list[PartInfo]:
    """Write the gzipped display file for one plate (layout in the module docstring); returns its parts.

    JSON: {"version":1,"origin":[x,y],"parts":[PartInfo fields + "offset" (first triangle), "count"]}.
    Triangle positions are object-space f32 (9 per triangle); colour u8 per triangle (file filament
    index, 0 = the part's own colour). Instances of one object share an offset.
    """
    entries, origin = _plate_entries(Path(source), info, plate, None)
    _write_entries(entries, origin, Path(dest), budget)
    return [e.info for e in entries]


def write_all_parts(source: Path, info: ModelInfo, dest_for, budget: int = BUDGET) -> dict[int, float | None]:
    """Write every plate's file from one load of the model; `dest_for(plate) -> Path`.
    Returns {plate: height_mm} (tallest part, each dropped to the bed)."""
    source = Path(source)
    model = _Model(source) if source.suffix.lower() == ".3mf" else None
    heights: dict[int, float | None] = {}
    try:
        for pl in info.plates:
            entries, origin = _plate_entries(source, info, pl.index, model)
            _write_entries(entries, origin, Path(dest_for(pl.index)), budget)
            hs = [e.info.bbox[5] - e.info.bbox[2] for e in entries]
            heights[pl.index] = round(max(hs), 3) if hs else None
            if model is not None:
                model._flat.clear()
    finally:
        if model is not None:
            model.close()
    return heights


def build_parts_files(source: Path, info_json: dict, dest_dir: Path) -> dict[int, float | None]:
    """Process-pool entry point: write `parts_<plate>.bin.gz` for every plate; {plate: height_mm}."""
    info = ModelInfo.from_json(info_json)
    return write_all_parts(Path(source), info, lambda n: Path(dest_dir) / f"parts_{n}.bin.gz")
