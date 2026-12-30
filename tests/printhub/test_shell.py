"""Lightweight "shell" models that make Auto-arrange fast: every mesh replaced by its outer hull."""
import os
from collections import Counter

import numpy as np

from printhub.library import shell
from printhub.library.parts import plate_parts, stl_to_3mf
from printhub.library.threemf import read_3mf

from threemf_build import Obj, Part, build_3mf


def sphere(n=20000, r=30.0):
    v = np.random.default_rng(1).normal(size=(n, 3))
    return v / np.linalg.norm(v, axis=1)[:, None] * r + [5.0, 7.0, 30.0]


def outside(verts, tris, pts):
    """How far the farthest of `pts` sticks out of the closed surface."""
    a, b, c = (verts[tris[:, i]] for i in range(3))
    n = np.cross(b - a, c - a)
    n /= np.linalg.norm(n, axis=1)[:, None]
    return max(float((pts @ k - d).max()) for k, d in zip(n, (n * a).sum(axis=1)))


def test_hull_is_small_closed_and_covers_the_points():
    pts = sphere()
    v, t = shell.hull(pts)
    assert len(t) < 1500
    edges = Counter((int(f[i]), int(f[(i + 1) % 3])) for f in t for i in range(3))
    assert all(n == 1 and edges[(b, a)] == 1 for (a, b), n in edges.items())
    assert outside(v, t, pts) < 0.3
    assert np.allclose(v.min(axis=0), pts.min(axis=0)) and np.allclose(v.max(axis=0), pts.max(axis=0))


def test_hull_of_a_flat_mesh_is_none():
    assert shell.hull(np.array([(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)], float)) is None


def write_sphere_stl(path):
    """A UV sphere with a few thousand triangles, as ASCII STL."""
    u, w = np.linspace(0, 2 * np.pi, 61), np.linspace(0, np.pi, 41)
    p = lambda i, j: 20 * np.array([np.cos(u[i]) * np.sin(w[j]), np.sin(u[i]) * np.sin(w[j]), np.cos(w[j])])  # noqa: E731
    tris = []
    for i in range(60):
        for j in range(40):
            tris += [(p(i, j), p(i, j + 1), p(i + 1, j + 1)), (p(i, j), p(i + 1, j + 1), p(i + 1, j))]
    path.write_text("solid s\n" + "".join(
        "facet normal 0 0 0\nouter loop\n" + "".join(f"vertex {x:.5f} {y:.5f} {z:.5f}\n" for x, y, z in f)
        + "endloop\nendfacet\n" for f in tris) + "endsolid s\n")


def test_shell_keeps_part_ids_and_sizes_and_is_smaller(tmp_path):
    write_sphere_stl(tmp_path / "ball.stl")
    full = stl_to_3mf(tmp_path / "ball.stl", tmp_path / "full.3mf")
    small = shell.shell_for(tmp_path / "ball.stl")
    assert small.suffix == ".3mf" and small.stat().st_size < full.stat().st_size * 0.6  # zip sizes differ a little per Python
    a, _ = plate_parts(full, read_3mf(full), 1)
    b, _ = plate_parts(small, read_3mf(small), 1)
    assert [q.id for q in a] == [q.id for q in b]
    assert np.allclose(a[0].bbox, b[0].bbox, atol=0.3)


def test_shell_of_a_component_3mf_keeps_the_plate(tmp_path):
    src = build_3mf(tmp_path / "two.3mf", [Obj(1, "a", 1, [Part(1), Part(2)]), Obj(2, "b", 1, [Part(1)])],
                    filaments=["#FF0000"])
    small = shell.shell_for(src)
    assert small != src
    a, _ = plate_parts(src, read_3mf(src), 1)
    b, _ = plate_parts(small, read_3mf(small), 1)
    assert [(q.id, q.name) for q in a] == [(q.id, q.name) for q in b]
    assert np.allclose([q.bbox for q in a], [q.bbox for q in b], atol=1e-3)


def test_shell_is_built_once_and_rebuilt_when_the_model_changes(tmp_path):
    src = build_3mf(tmp_path / "one.3mf", [Obj(1, "a", 1, [Part(1)])], filaments=["#FF0000"])
    small = shell.shell_for(src)
    first = small.stat().st_mtime_ns
    assert shell.shell_for(src).stat().st_mtime_ns == first
    os.utime(src, ns=(first + 10**9, first + 10**9))
    assert shell.shell_for(src).stat().st_mtime_ns != first


def test_a_model_that_cannot_be_shelled_is_used_as_it_is(tmp_path):
    bad = tmp_path / "broken.3mf"
    bad.write_bytes(b"not a zip")
    assert shell.shell_for(bad) == bad
    prusa = build_3mf(tmp_path / "prusa.3mf", [Obj(1, "a", 1, [Part(1), Part(2)])], prusa=True, filaments=["#FF0000"])
    assert shell.shell_for(prusa) == prusa   # Prusa volumes point at triangle numbers, so the mesh must stay
