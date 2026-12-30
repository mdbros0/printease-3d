"""A top-view PNG of a sliced plate drawn from its G-code in the colours it was sliced with.

The CLI slice carries no thumbnail and the 3MF's own picture shows the designer's colours, so this is what the
printer's file list and the job card show instead. Pure numpy + zlib (no imaging library)."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np

from .toolpath import parse

SIZE = 256


def _png(rgba: np.ndarray) -> bytes:
    h, w, _ = rgba.shape
    raw = b"".join(b"\x00" + rgba[y].tobytes() for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    h = hex_colour.strip().lstrip("#")[:6]
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return 204, 204, 204


def render_top_view(gcode: Path, colours: list[str], size: int = SIZE) -> bytes | None:
    """PNG bytes, or None when the G-code has no extrusion."""
    types, _layers, (sx, sy, sz, ex, ey, _ez), (st, sk, _sp, _sw), _trav = parse(gcode)
    if not len(sx):
        return None
    x0, y0, x1, y1, z = (np.asarray(a, dtype=np.float32) for a in (sx, sy, ex, ey, sz))
    tool = np.asarray(sk, dtype=np.int64)
    keep = np.asarray(st) >= 0
    x0, y0, x1, y1, z, tool = x0[keep], y0[keep], x1[keep], y1[keep], z[keep], tool[keep]
    if not len(x0):
        return None
    xs, ys = np.concatenate([x0, x1]), np.concatenate([y0, y1])
    pad = 6.0
    minx, maxx, miny, maxy = xs.min() - pad, xs.max() + pad, ys.min() - pad, ys.max() + pad
    scale = (size - 8) / max(maxx - minx, maxy - miny, 1.0)
    ox = (size - (maxx - minx) * scale) / 2
    oy = (size - (maxy - miny) * scale) / 2
    zmax = float(z.max()) or 1.0
    palette = np.array([_rgb(c) for c in colours] or [(204, 204, 204)], dtype=np.float32)
    img = np.zeros((size, size, 4), dtype=np.uint8)
    # chunked so a big plate does not build one huge sample array; later segments (higher layers) overwrite earlier ones
    for a in range(0, len(x0), 200_000):
        sl = slice(a, a + 200_000)
        px0, py0 = (x0[sl] - minx) * scale + ox, (maxy - y0[sl]) * scale + oy
        px1, py1 = (x1[sl] - minx) * scale + ox, (maxy - y1[sl]) * scale + oy
        n = np.maximum(1, np.ceil(np.hypot(px1 - px0, py1 - py0)).astype(np.int64))
        idx = np.repeat(np.arange(len(px0)), n)
        t = (np.arange(int(n.sum())) - np.repeat(np.cumsum(n) - n, n)) / np.repeat(n, n)
        px = np.rint(px0[idx] + (px1[idx] - px0[idx]) * t).astype(np.int64)
        py = np.rint(py0[idx] + (py1[idx] - py0[idx]) * t).astype(np.int64)
        shade = (0.6 + 0.4 * z[sl][idx] / zmax)[:, None]
        base = palette[np.clip(tool[sl][idx], 0, len(palette) - 1)]
        rgb = np.clip(base * shade, 0, 255).astype(np.uint8)
        for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)):  # 2 x 2 px dots so thin lines still read as a surface
            qx, qy = px + dx, py + dy
            m = (qx >= 0) & (qx < size) & (qy >= 0) & (qy < size)
            img[qy[m], qx[m], :3] = rgb[m]
            img[qy[m], qx[m], 3] = 255
    return _png(img)


def render_mesh(verts: np.ndarray, tris: np.ndarray, size: int = SIZE, base: tuple[int, int, int] = (150, 170, 190)) -> bytes | None:
    """A shaded three-quarter view of a mesh on a transparent background (for models that carry no picture, like an STL).
    Small z-buffer rasteriser: big triangles are filled, sub-pixel ones are splatted by their centre."""
    if len(tris) == 0:
        return None
    v = np.asarray(verts, dtype=np.float64)[np.asarray(tris).reshape(-1)].reshape(-1, 3, 3)
    if len(v) > 400_000:
        v = v[:: len(v) // 400_000 + 1]
    az, el = np.radians(35.0), np.radians(28.0)
    ca, sa, ce, se = np.cos(az), np.sin(az), np.cos(el), np.sin(el)
    x = v[..., 0] * ca - v[..., 1] * sa                       # spin about z
    y0 = v[..., 0] * sa + v[..., 1] * ca
    px = x
    py = v[..., 2] * ce - y0 * se                              # screen up
    depth = y0 * ce + v[..., 2] * se                           # towards the camera is smaller
    lo = np.array([px.min(), py.min()]); hi = np.array([px.max(), py.max()])
    span = max(hi[0] - lo[0], hi[1] - lo[1], 1e-9)
    pad = 0.08 * size
    k = (size - 2 * pad) / span
    sx = (px - lo[0]) * k + pad + (size - 2 * pad - (hi[0] - lo[0]) * k) / 2
    sy = size - ((py - lo[1]) * k + pad + (size - 2 * pad - (hi[1] - lo[1]) * k) / 2)
    n = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])
    ln = np.linalg.norm(n, axis=1)
    ok = ln > 1e-12
    n[ok] /= ln[ok][:, None]
    light = np.array([-0.4, -0.5, 0.8]); light /= np.linalg.norm(light)
    lam = np.abs(n @ light)                                    # two-sided so open meshes still read
    shade = 0.35 + 0.65 * lam
    zb = np.full((size, size), np.inf)
    img = np.zeros((size, size, 4), dtype=np.uint8)
    col = np.clip(np.outer(shade, np.array(base)), 0, 255).astype(np.uint8)
    tri_depth = depth.mean(axis=1)
    x0, x1 = sx.min(axis=1), sx.max(axis=1)
    y0_, y1 = sy.min(axis=1), sy.max(axis=1)
    big = ((x1 - x0) * (y1 - y0_)) > 4
    for i in np.flatnonzero(~big):                             # tiny: one 2x2 splat at the centre
        cx, cy = int(sx[i].mean()), int(sy[i].mean())
        for dy in (0, 1):
            for dx in (0, 1):
                xx, yy = cx + dx, cy + dy
                if 0 <= xx < size and 0 <= yy < size and tri_depth[i] < zb[yy, xx]:
                    zb[yy, xx] = tri_depth[i]; img[yy, xx, :3] = col[i]; img[yy, xx, 3] = 255
    for i in np.flatnonzero(big):
        ax, ay, bx, by, cx, cy = sx[i, 0], sy[i, 0], sx[i, 1], sy[i, 1], sx[i, 2], sy[i, 2]
        den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(den) < 1e-9:
            continue
        xa, xb = max(int(x0[i]), 0), min(int(x1[i]) + 1, size - 1)
        ya, yb = max(int(y0_[i]), 0), min(int(y1[i]) + 1, size - 1)
        gx, gy = np.meshgrid(np.arange(xa, xb + 1) + 0.5, np.arange(ya, yb + 1) + 0.5)
        w0 = ((by - cy) * (gx - cx) + (cx - bx) * (gy - cy)) / den
        w1 = ((cy - ay) * (gx - cx) + (ax - cx) * (gy - cy)) / den
        w2 = 1 - w0 - w1
        inside = (w0 >= -0.02) & (w1 >= -0.02) & (w2 >= -0.02)
        if not inside.any():
            continue
        z = w0 * depth[i, 0] + w1 * depth[i, 1] + w2 * depth[i, 2]
        cur = zb[ya:yb + 1, xa:xb + 1]
        win = inside & (z < cur)
        cur[win] = z[win]
        patch = img[ya:yb + 1, xa:xb + 1]
        patch[win, :3] = col[i]; patch[win, 3] = 255
    if not img[..., 3].any():
        return None
    return _png(img)
