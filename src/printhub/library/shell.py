"""Lightweight copies of models for Auto-arrange.

Arranging only needs each part's outline, but reading, rewriting and handing OrcaSlicer a detailed mesh
took about 25 s on a large model. A "shell" is the same 3MF (same objects, plates and settings) with every
mesh replaced by its convex hull. It is built once, kept next to the model, and used for arranging only:
slicing always reads the real file.
"""
from __future__ import annotations

import logging
import os
import re
import tempfile
import zipfile
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

_DIRECTIONS = 600       # outermost point kept along each; the hull is within about 0.3 % of the true outline
_CHUNK = 20_000
_MESH = re.compile(rb"<mesh\b[^>]*>.*?</mesh>", re.S)
_VERTEX = re.compile(rb"<vertex\b[^>]*>")
_XYZ = [re.compile(rb"\s" + axis + rb"""\s*=\s*["']([^"']+)["']""") for axis in (b"x", b"y", b"z")]
_FAST = re.compile(rb'<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"')


def _directions() -> np.ndarray:
    i = np.arange(_DIRECTIONS) + 0.5
    z = 1 - 2 * i / _DIRECTIONS
    a = i * np.pi * (3 - 5 ** 0.5)
    r = np.sqrt(1 - z * z)
    return np.vstack([np.column_stack([r * np.cos(a), r * np.sin(a), z]), np.eye(3), -np.eye(3)])


def _outermost(pts: np.ndarray) -> np.ndarray:
    d = _directions().T
    best = np.full(d.shape[1], -np.inf)
    keep = np.zeros(d.shape[1], dtype=int)
    for start in range(0, len(pts), _CHUNK):
        dots = pts[start:start + _CHUNK] @ d
        arg = dots.argmax(axis=0)
        val = dots[arg, np.arange(d.shape[1])]
        better = val > best
        best[better], keep[better] = val[better], arg[better] + start
    return pts[np.unique(keep)]


def hull(points: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """(vertices, triangles) of the convex hull, wound outwards; None when the points are flat."""
    if len(points) < 4:
        return None
    p = _outermost(np.asarray(points, dtype=float))
    eps = 1e-7 * max(float(np.ptp(p, axis=0).max()), 1e-9)
    a = int(p[:, 0].argmin())
    b = int(((p - p[a]) ** 2).sum(axis=1).argmax())
    c = int((np.cross(p - p[a], p[b] - p[a]) ** 2).sum(axis=1).argmax())
    normal = np.cross(p[b] - p[a], p[c] - p[a])
    length = np.linalg.norm(normal)
    if length <= eps:
        return None
    height = (p - p[a]) @ (normal / length)
    d = int(np.abs(height).argmax())
    if abs(height[d]) <= eps * 10:
        return None
    if height[d] > 0:
        b, c = c, b
    faces = np.array([(a, b, c), (a, d, b), (b, d, c), (c, d, a)])

    def planes(f):
        n = np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]])
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-30)[:, None]
        return n, (n * p[f[:, 0]]).sum(axis=1)

    normals, offsets = planes(faces)
    for i in range(len(p)):
        seen = normals @ p[i] - offsets > eps
        if not seen.any():
            continue
        edges = {(int(f[k]), int(f[(k + 1) % 3])) for f in faces[seen] for k in range(3)}
        new = np.array([(u, v, i) for u, v in edges if (v, u) not in edges])
        n, o = planes(new)
        faces = np.vstack([faces[~seen], new])
        normals = np.vstack([normals[~seen], n])
        offsets = np.concatenate([offsets[~seen], o])
    used, tri = np.unique(faces, return_inverse=True)
    return p[used], tri.reshape(-1, 3)


def _vertices(mesh: bytes) -> np.ndarray:
    found = _FAST.findall(mesh)
    if len(found) != len(_VERTEX.findall(mesh)):   # attributes in another order or quoting
        found = [[axis.search(tag).group(1) for axis in _XYZ] for tag in _VERTEX.findall(mesh)]
    return np.array(found, dtype=float).reshape(-1, 3)


def _shrink(m: re.Match) -> bytes:
    mesh = m.group(0)
    h = hull(_vertices(mesh))
    if h is None:
        return mesh
    v, t = h
    return ("<mesh><vertices>" + "".join(f'<vertex x="{x:.5f}" y="{y:.5f}" z="{z:.5f}"/>' for x, y, z in v)
            + "</vertices><triangles>" + "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in t)
            + "</triangles></mesh>").encode()


def _build(source: Path, dest: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="shell-") as td:
        if source.suffix.lower() == ".stl":
            from .parts import stl_to_3mf
            source = stl_to_3mf(source, Path(td) / "wrapped.3mf")
        with zipfile.ZipFile(source) as zin:
            for name in zin.namelist():
                if name.endswith("Slic3r_PE_model.config") and b"<volume " in zin.read(name):
                    raise ValueError("volumes are triangle ranges")
            part = dest.with_name(dest.name + ".part")
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zout:
                for name in zin.namelist():
                    data = zin.read(name)
                    if name.lower().endswith(".model"):
                        data = _MESH.sub(_shrink, data)
                    zout.writestr(name, data)
        os.replace(part, dest)


def light(source: Path, info):
    """(file, info) to arrange with: the shell, with its own info when it is a wrapped STL."""
    from .threemf import read_3mf

    small = shell_for(source)
    if small != source and Path(source).suffix.lower() == ".stl":
        info = read_3mf(small)
    return small, info


def shell_for(source: Path) -> Path:
    """The cached shell of a model file (3MF or STL), building it if missing or older than the model.
    Anything that cannot be shelled comes back as the model itself, so arranging still works, only slower."""
    source = Path(source)
    if source.suffix.lower() not in (".3mf", ".stl"):
        return source
    dest = source.with_name(f"{source.stem}.arrange.3mf")
    try:
        if not (dest.is_file() and dest.stat().st_mtime_ns >= source.stat().st_mtime_ns):
            _build(source, dest)
        return dest
    except Exception as e:  # noqa: BLE001 - a speed-up must never stop arranging
        log.warning("no arrange shell for %s: %s", source, e)
        dest.with_name(dest.name + ".part").unlink(missing_ok=True)
        return source
