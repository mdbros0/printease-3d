"""Split into parts: every loose piece of a plate becomes its own part in a new one-plate 3MF, so one can be printed.

A piece is a set of triangles joined by shared corners. An inside-out shell is a cavity and stays with the piece
around it. Pieces already on the bed keep their places; if any stands higher (an assembled model), all are put on the
bed and OrcaSlicer arranges them. Pieces that don't fit one plate together are still split (untick some, then arrange).
"""
from __future__ import annotations

import subprocess
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import quoteattr

import numpy as np

from orcaslicer_mcp import orca

from .combine import _items, _key, _with_filaments
from .parts import _apply, _Model, _plate_entries
from .slicing import MACHINE, VENDOR
from .threemf import MODIFIER_SUBTYPES, ModelInfo

MAX_PIECES = 200
ON_BED_MM = 0.2


class SplitError(ValueError):
    """Why this model cannot be split (shown to the user as is)."""


@dataclass
class SplitResult:
    path: Path
    pieces: int
    arranged: bool   # False: they didn't fit one plate together and may overlap


@dataclass
class _Piece:
    name: str
    verts: np.ndarray
    tris: np.ndarray
    tool: int


def _components(n: int, tris: np.ndarray) -> np.ndarray:
    """A label per vertex: the same for vertices joined by triangles (union by smallest root, then pointer jumping)."""
    lab = np.arange(n)
    a = np.concatenate([tris[:, 0], tris[:, 1]])
    b = np.concatenate([tris[:, 1], tris[:, 2]])
    while True:
        ra, rb = lab[a], lab[b]
        diff = ra != rb
        if not diff.any():
            return lab
        a, b, ra, rb = a[diff], b[diff], ra[diff], rb[diff]
        np.minimum.at(lab, np.maximum(ra, rb), np.minimum(ra, rb))
        while True:
            up = lab[lab]
            if (up == lab).all():
                break
            lab = up


def _loose(verts: np.ndarray, tris: np.ndarray) -> list[tuple[np.ndarray, np.ndarray]]:
    """(verts, tris) of each loose piece, largest volume first."""
    uniq, inv = np.unique(np.round(verts, 5), axis=0, return_inverse=True)
    t = inv.reshape(-1)[tris]
    t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]
    if not len(t):
        return []
    _, comp = np.unique(_components(len(uniq), t)[t[:, 0]], return_inverse=True)
    comp = comp.reshape(-1)
    n = int(comp.max()) + 1
    p = uniq - uniq.mean(axis=0)
    vol = np.bincount(comp, np.einsum("ij,ij->i", p[t[:, 0]], np.cross(p[t[:, 1]], p[t[:, 2]])) / 6, n)
    lo, hi = np.full((n, 3), np.inf), np.full((n, 3), -np.inf)
    for k in range(3):
        np.minimum.at(lo, comp, uniq[t[:, k]])
        np.maximum.at(hi, comp, uniq[t[:, k]])
    owner = np.arange(n)
    solid = vol > 0
    for i in np.flatnonzero(~solid):   # a cavity: it belongs to the smallest piece around it
        around = np.flatnonzero(solid & (lo <= lo[i] + 1e-4).all(axis=1) & (hi >= hi[i] - 1e-4).all(axis=1))
        if len(around):
            owner[i] = around[np.argmin(vol[around])]
    keep = np.unique(owner)
    if len(keep) > MAX_PIECES:
        raise SplitError(f"This model has {len(keep)} loose pieces, too many to split (the limit is {MAX_PIECES})")
    group = owner[comp]
    out = []
    for i in sorted(keep, key=lambda i: -abs(vol[i])):
        mine = t[group == i]
        used, local = np.unique(mine, return_inverse=True)
        out.append((uniq[used], local.reshape(-1, 3)))
    return out


def _write(pieces: list[_Piece], dst: Path) -> Path:
    core = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
    head = '<?xml version="1.0" encoding="UTF-8"?>'
    objs, items, conf, inst = [], [], [], []
    for i, p in enumerate(pieces, 1):
        lo, hi = p.verts.min(axis=0), p.verts.max(axis=0)
        c = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])   # each part turns and moves about its own middle
        v = "".join(f'<vertex x="{x:.5f}" y="{y:.5f}" z="{z:.5f}"/>' for x, y, z in (p.verts - c).tolist())
        t = "".join(f'<triangle v1="{a}" v2="{b}" v3="{d}"/>' for a, b, d in p.tris.tolist())
        objs.append(f'<object id="{i}" name={quoteattr(p.name)} type="model"><mesh><vertices>{v}</vertices><triangles>{t}</triangles></mesh></object>')
        items.append(f'<item objectid="{i}" transform="1 0 0 0 1 0 0 0 1 {c[0]:.5f} {c[1]:.5f} {c[2]:.5f}" printable="1"/>')
        conf.append(f'<object id="{i}"><metadata key="name" value={quoteattr(p.name)}/><metadata key="extruder" value="{p.tool}"/></object>')
        inst.append(f'<model_instance><metadata key="object_id" value="{i}"/><metadata key="instance_id" value="0"/></model_instance>')
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", f'{head}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr("_rels/.rels", f'{head}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr("3D/3dmodel.model", f'{head}<model unit="millimeter" xmlns="{core}"><metadata name="Application">BambuStudio-02.00.00.00</metadata>'
                   f'<resources>{"".join(objs)}</resources><build>{"".join(items)}</build></model>')
        z.writestr("Metadata/model_settings.config", f'{head}<config>{"".join(conf)}<plate><metadata key="plater_id" value="1"/>{"".join(inst)}</plate></config>')
    return dst


def _refuse_modifiers(source: Path, object_ids: set[str]) -> None:
    m = _Model(source)
    try:
        for oid in object_ids:
            if any(sub in MODIFIER_SUBTYPES for sub, _e in m.settings.parts.get(oid, {}).values()):
                raise SplitError(f"{m.name_of(oid)} has cut-outs or modifiers, which splitting would lose")
    finally:
        m.close()


def split_plate(source: Path, info: ModelInfo, plate: int, name: str, process: str, work: Path) -> SplitResult:
    source = Path(source)
    work.mkdir(parents=True, exist_ok=True)
    entries, _origin = _plate_entries(source, info, plate, None)
    is_3mf = source.suffix.lower() == ".3mf"
    for e in entries:
        if len(e.info.colours) > 1:
            raise SplitError(f"{e.info.name} has several colours, which splitting would lose")
    if is_3mf:
        _refuse_modifiers(source, {e.info.object_id for e in entries})
    union: list[tuple[str, str]] = []
    pieces: list[_Piece] = []
    for e in entries:
        k = _key(info, e.info.colours[0])
        if k not in union:
            union.append(k)
        m = e.info.transform
        m12 = [m[i] for i in (0, 1, 2, 4, 5, 6, 8, 9, 10, 12, 13, 14)]
        v, t, _c = e.mesh
        if np.linalg.det(np.array(m12[:9]).reshape(3, 3)) < 0:   # mirrored: keep the faces pointing out
            t = t[:, ::-1]
        loose = _loose(_apply(m12, v), t)
        label = name if len(entries) == 1 else e.info.name
        for i, (pv, pt) in enumerate(loose, 1):
            pieces.append(_Piece(f"{label} {i}" if len(loose) > 1 else label, pv, pt, union.index(k) + 1))
    if len(pieces) > MAX_PIECES:
        raise SplitError(f"This model has {len(pieces)} loose pieces, too many to split (the limit is {MAX_PIECES})")
    if len(pieces) < 2:
        raise SplitError("This model is one solid piece, so there is nothing to split")
    if len(pieces) == len(entries):
        raise SplitError("Every part here is already separate and solid, so there is nothing to split")
    base = source if is_3mf else None   # the designer's own settings travel with the parts
    raised = any(p.verts[:, 2].min() > ON_BED_MM for p in pieces)
    for p in pieces:
        p.verts = p.verts - np.array([0, 0, p.verts[:, 2].min()])
    model = _with_filaments(_write(pieces, work / "pieces.3mf"), work / "split.3mf", union)
    arranged = True
    if raised:
        try:
            out = orca.arrange_3mf(model, VENDOR, MACHINE, process, work / "arrange")
            arranged = _items(out) == len(pieces)
            model = out if arranged else model
        except (orca.OrcaError, subprocess.TimeoutExpired):
            arranged = False
    return SplitResult(_with_filaments(model, work / "result.3mf", union, base=base), len(pieces), arranged)
