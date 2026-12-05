"""A simple software renderer for build specs: orthographic, flat colours (each block's average texture colour,
app/assets.avg_color), one shade per face direction, painter's algorithm, darker outlines so blocks can be counted.
Unknown parts (no evidence) draw as hatched grey. No texture is ever written to the output.
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
from PIL import Image

from app import assets, shapes
from app.model3d import spec as S

BG = (214, 224, 236)
UNKNOWN = (150, 150, 150)
FALLBACK = (170, 120, 170)
# azimuth of the camera, degrees: 0 = in front of the build, +90 = to its right
AZIMUTH = {"front": 0, "front-right corner": 45, "right": 90, "back-right corner": 135, "back": 180,
           "back-left corner": -135, "left": -90, "front-left corner": -45, "top": 0}
# shade per face normal (x, y, z)
SHADE = {(0, 1, 0): 1.0, (0, -1, 0): 0.5, (0, 0, -1): 0.82, (0, 0, 1): 0.82, (1, 0, 0): 0.66, (-1, 0, 0): 0.66}
CORNERS = {"front-left": -45, "front-right": 45, "back-left": -135, "back-right": 135}


def colour(block_id: str | None) -> tuple[int, int, int]:
    if not block_id:
        return UNKNOWN
    c = assets.avg_color(block_id) or assets.avg_color(shapes.material_of(block_id) or "")
    return tuple(int(v) for v in c) if c else FALLBACK


def camera(side: str, elevation_deg: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(v towards the viewer, screen right, screen up)."""
    el = math.radians(90 if side == "top" else max(-10.0, min(89.0, elevation_deg)))
    az = math.radians(AZIMUTH.get(side, 0))
    v = np.array([math.sin(az) * math.cos(el), math.sin(el), -math.cos(az) * math.cos(el)])
    up = np.array([0.0, 1.0, 0.0]) if abs(v[1]) < 0.99 else np.array([math.sin(az), 0.0, -math.cos(az)]) * -1
    r = np.cross(v, up)
    r /= np.linalg.norm(r)
    u = np.cross(r, v)
    return v, r, u


def _faces(box):
    (x0, y0, z0), (x1, y1, z1) = box
    return [((0, 1, 0), [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]),
            ((0, -1, 0), [(x0, y0, z0), (x0, y0, z1), (x1, y0, z1), (x1, y0, z0)]),
            ((0, 0, -1), [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)]),
            ((0, 0, 1), [(x0, y0, z1), (x0, y1, z1), (x1, y1, z1), (x1, y0, z1)]),
            ((-1, 0, 0), [(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)]),
            ((1, 0, 0), [(x1, y0, z0), (x1, y0, z1), (x1, y1, z1), (x1, y1, z0)])]


def _boxes_for(spec: S.BuildSpec, vox: dict, pos, v: S.Voxel):
    def nb(dx, dz):
        o = vox.get((pos[0] + dx, pos[1], pos[2] + dz))
        return o is not None and o.form in ("post", "cube")
    boxes = S.cell_boxes(v, nb if v.form == "post" else None)
    if v.form == "panel":
        bid = spec.parts[v.part].block_id or ""
        if shapes.shape_of(bid) == "pane" or bid.endswith("_pane") or bid == "iron_bars":
            boxes = S.pane_centre(boxes, v.facing)
    return boxes


def render(spec: S.BuildSpec, side: str, elevation_deg: float = 25.0, size: int = 768,
           highlight: set[int] | None = None) -> Image.Image:
    """The spec from one side, with a depth buffer. `highlight` = part indices drawn normally, the rest faded
    (None = all normal)."""
    vox = S.voxels(spec)
    if not vox:
        return Image.new("RGB", (size, size), BG)
    v, r, u = camera(side, elevation_deg)
    quads = []
    for pos, vx in vox.items():
        part = spec.parts[vx.part]
        base = colour(part.block_id)
        for box in _boxes_for(spec, vox, pos, vx):
            full = box == ((0, 0, 0), (1, 1, 1))
            for n, quad in _faces(box):
                if np.dot(n, v) <= 1e-6:
                    continue
                if full:   # skip a cube face hidden by a neighbouring full cube
                    o = vox.get((pos[0] + n[0], pos[1] + n[1], pos[2] + n[2]))
                    if o is not None and o.form == "cube":
                        continue
                quads.append((np.array(quad, dtype=float) + np.array(pos, dtype=float), n, base,
                              not part.evidence, vx.part))
    allp = np.concatenate([q[0] for q in quads])
    sx, sy = allp @ r, allp @ u
    span = max(sx.max() - sx.min(), sy.max() - sy.min(), 1.0)
    scale = size * 0.9 / span
    cx, cy = (sx.max() + sx.min()) / 2, (sy.max() + sy.min()) / 2
    rgb = np.empty((size, size, 3), dtype=np.float32)
    rgb[:] = BG
    zbuf = np.full((size, size), -np.inf, dtype=np.float64)
    for pts, n, base, unknown, pi in quads:
        X = size / 2 + (pts @ r - cx) * scale
        Y = size / 2 - (pts @ u - cy) * scale
        Z = pts @ v
        x0, x1 = max(int(math.floor(X.min())), 0), min(int(math.ceil(X.max())) + 1, size)
        y0, y1 = max(int(math.floor(Y.min())), 0), min(int(math.ceil(Y.max())) + 1, size)
        if x1 <= x0 or y1 <= y0:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
        # inside a convex quad: same side of all 4 edges; distance to the nearest edge for outlines
        inside = np.ones_like(gx, dtype=bool)
        sign = None
        dmin = np.full_like(gx, np.inf)
        for k in range(4):
            ax, ay, bx, by = X[k], Y[k], X[(k + 1) % 4], Y[(k + 1) % 4]
            ex, ey = bx - ax, by - ay
            ln = math.hypot(ex, ey) or 1e-9
            cr = (ex * (gy - ay) - ey * (gx - ax)) / ln
            if sign is None:
                area = sum(X[i] * Y[(i + 1) % 4] - X[(i + 1) % 4] * Y[i] for i in range(4))
                sign = 1.0 if area > 0 else -1.0
            inside &= cr * sign >= -0.01
            dmin = np.minimum(dmin, np.abs(cr))
        if not inside.any():
            continue
        # depth on the quad's plane, from three of its corners
        A = np.array([[X[0], Y[0], 1], [X[1], Y[1], 1], [X[2], Y[2], 1]])
        try:
            a, b, c = np.linalg.solve(A, Z[:3])
        except np.linalg.LinAlgError:
            continue
        depth = a * gx + b * gy + c + 1e-4 * (np.dot(n, v))
        zb = zbuf[y0:y1, x0:x1]
        win = inside & (depth > zb)
        if not win.any():
            continue
        sh = SHADE[tuple(n)]
        col = np.array(base, dtype=np.float32) * sh
        if highlight is not None and pi not in highlight:
            col = col * 0.35 + 255 * 0.65
        px = np.broadcast_to(col, gx.shape + (3,)).copy()
        if unknown:
            stripe = ((np.floor(gx) - np.floor(gy)) % 8) < 2
            px[stripe] = np.array((95, 95, 95), dtype=np.float32) * sh
        px[dmin < 0.9] *= 0.6
        zb[win] = depth[win]
        rgb[y0:y1, x0:x1][win] = px[win]
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))


def corner_views(elevation_deg: float = 30.0) -> list[tuple[str, str, float]]:
    """(file stem, side, elevation) for the 4 corners and the top."""
    return [("corner_front_left", "front-left corner", elevation_deg),
            ("corner_front_right", "front-right corner", elevation_deg),
            ("corner_back_left", "back-left corner", elevation_deg),
            ("corner_back_right", "back-right corner", elevation_deg),
            ("top", "top", 90.0)]
