"""Snap shape-wall marker clicks to the centre of each marker's FRONT face.

The 4 magenta markers sit in the item plane, so the homography must use the centre of each marker's front
face (the face pointing at the viewer). Seen from close by, a marker also shows a large top or bottom face and a
side face; a click on the middle of the visible cube lands on those, about half a block off (this happened with
the first shape-wall fixtures). For each marker the magenta blob around the click is split into faces by
brightness; the face farthest from the image centre is the front face (the other visible faces point toward the
camera, so they lie on the centre side), and its pixel centroid replaces the click. The four front faces'
colours are reported as a check: they point the same way in the same light, so they should agree.
"""
from __future__ import annotations

import numpy as np
from PIL import Image

SEED_RADIUS = 0.03   # a magenta pixel must lie this close to the click (share of the image width)
MIN_FACE_PX = 40


def _magenta(rgb: np.ndarray) -> np.ndarray:
    r, g, b = rgb[..., 0].astype(float), rgb[..., 1].astype(float), rgb[..., 2].astype(float)
    return (r > 1.5 * g + 4) & (b > 1.5 * g + 4) & (np.abs(r - b) < 0.45 * np.maximum(r, b) + 6)


def _component(mask: np.ndarray, seed: tuple[int, int]) -> np.ndarray:
    """Connected component of `mask` nearest to seed (4-connectivity, iterative)."""
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return mask & False
    d = (ys - seed[0]) ** 2 + (xs - seed[1]) ** 2
    start = (int(ys[d.argmin()]), int(xs[d.argmin()]))
    out = np.zeros_like(mask)
    stack = [start]
    out[start] = True
    H, W = mask.shape
    while stack:
        y, x = stack.pop()
        for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
            if 0 <= ny < H and 0 <= nx < W and mask[ny, nx] and not out[ny, nx]:
                out[ny, nx] = True
                stack.append((ny, nx))
    return out


def _faces(rgb: np.ndarray, blob: np.ndarray, k: int = 3) -> list[dict]:
    """Split the blob's pixels into k brightness clusters (1-D k-means on luminance)."""
    lum = rgb[blob] @ np.array([0.2126, 0.7152, 0.0722])
    centers = np.quantile(lum, np.linspace(0.15, 0.85, k))
    for _ in range(20):
        lab = np.abs(lum[:, None] - centers[None]).argmin(1)
        centers = np.array([lum[lab == i].mean() if (lab == i).any() else centers[i] for i in range(k)])
    ys, xs = np.nonzero(blob)
    out = []
    for i in range(k):
        sel = lab == i
        if sel.sum() < MIN_FACE_PX:
            continue
        face = np.zeros_like(blob)
        face[ys[sel], xs[sel]] = True
        out.append({"mask": face, "color": rgb[face].mean(0), "n": int(sel.sum())})
    return out


def refine(img: Image.Image, clicks: dict[str, list[float]]) -> dict:
    """Return {"points": {name: [x, y]}, "front_color": [r, g, b], "moved_px": {name: d}} or raise ValueError."""
    rgb = np.asarray(img.convert("RGB"))
    H, W = rgb.shape[:2]
    mag = _magenta(rgb)
    per = {}
    for name, (cx, cy) in clicks.items():
        x0 = y0 = 0
        sub = rgb
        near = np.zeros_like(mag)
        r = int(SEED_RADIUS * W)
        near[max(0, int(cy) - r):int(cy) + r, max(0, int(cx) - r):int(cx) + r] = True
        if not (mag & near).any():
            raise ValueError(f"No magenta marker found near the {name} click.")
        blob = _component(mag, (int(cy), int(cx)))   # the whole marker, seeded at the nearest magenta pixel
        if blob.sum() < 3 * MIN_FACE_PX:
            raise ValueError(f"No magenta marker found near the {name} click.")
        per[name] = (x0, y0, sub, _faces(sub, blob))
    # The front face: a corner marker's other visible faces (a side and a top or bottom) point toward the camera,
    # so they lie on the image-centre side of it; the front face is the face farthest from the image centre.
    centre = np.array([W / 2, H / 2])
    points, moved, colors = {}, {}, []
    for name, (x0, y0, sub, fs) in per.items():
        def dist(f):
            ys, xs = np.nonzero(f["mask"])
            return np.linalg.norm(np.array([xs.mean() + x0, ys.mean() + y0]) - centre)
        f = max(fs, key=dist)
        comp = _component(f["mask"], tuple(int(v) for v in np.argwhere(f["mask"]).mean(0)))
        ys, xs = np.nonzero(comp if comp.sum() >= MIN_FACE_PX else f["mask"])
        px, py = float(xs.mean() + x0), float(ys.mean() + y0)
        points[name] = [round(px, 1), round(py, 1)]
        moved[name] = round(float(np.hypot(px - clicks[name][0], py - clicks[name][1])), 1)
        colors.append(f["color"])
    # All front faces point the same way in the same light: their colours should agree.
    spread = float(max(np.linalg.norm(a - b) for a in colors for b in colors))
    best = np.mean(colors, axis=0)
    return {"points": points, "front_color": [round(float(v)) for v in best], "front_color_spread": round(spread, 1),
            "moved_px": moved}
