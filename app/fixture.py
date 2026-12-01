"""Shape-wall fixtures: map the wall grid onto a screenshot from 4 clicked marker centres.

The 4 magenta markers sit on the same lattice as the cells (eval/shape_wall_layout.json gives every
position in wall units u, v). A perspective transform (homography) from wall units to image pixels is
solved from the 4 clicks; each cell's box is the image-space bounding box of its 1 x 1 block front face.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np

from app.config import REPO_ROOT

LAYOUT_PATH = REPO_ROOT / "eval" / "shape_wall_layout.json"
SAMPLES_DIR = REPO_ROOT / "samples"
NAME_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")


def layout() -> dict:
    return json.loads(LAYOUT_PATH.read_text())


def homography(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """3x3 H with dst ~ H @ src, from 4 point pairs (direct linear transform)."""
    a = []
    for (x, y), (u, v) in zip(src, dst):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y, -u])
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y, -v])
    _, _, vt = np.linalg.svd(np.asarray(a, dtype=float))
    h = vt[-1].reshape(3, 3)
    return h / h[2, 2]


def project(h: np.ndarray, pts: np.ndarray) -> np.ndarray:
    p = np.c_[pts, np.ones(len(pts))] @ h.T
    return p[:, :2] / p[:, 2:3]


def cell_boxes(clicks: dict[str, list[float]], width: int, height: int, lay: dict | None = None) -> list[dict]:
    """clicks: marker name -> [x, y] image pixels. Returns one entry per cell with an integer box
    [x0, y0, x1, y1] in image pixels (clipped to the image) and the projected face quad."""
    lay = lay or layout()
    names = lay["marker_click_order"]
    src = np.array([[lay["markers"][n]["u"], lay["markers"][n]["v"]] for n in names])
    dst = np.array([clicks[n] for n in names], dtype=float)
    h = homography(src, dst)
    out = []
    for c in lay["cells"]:
        quad = project(h, np.array([[c["u"] - .5, c["v"] - .5], [c["u"] + .5, c["v"] - .5],
                                    [c["u"] + .5, c["v"] + .5], [c["u"] - .5, c["v"] + .5]]))
        q = np.round(quad, 6)  # SVD noise: 59.9999999 must not floor to 59
        x0, y0 = np.floor(q.min(0)).astype(int)
        x1, y1 = np.ceil(q.max(0)).astype(int)
        box = [int(max(0, x0)), int(max(0, y0)), int(min(width, x1)), int(min(height, y1))]
        out.append({"block_id": c["block_id"], "material": c["material"], "shape": c["shape"],
                    "col": c["col"], "row": c["row"], "box": box,
                    "quad": [[round(float(x), 1), round(float(y), 1)] for x, y in quad]})
    return out


def fixture_payload(screenshot: str, clicks: dict, width: int, height: int) -> dict:
    lay = layout()
    return {
        "kind": "shape_wall", "screenshot": screenshot, "image_size": [width, height],
        "layout": "eval/shape_wall_layout.json", "marker_click_order": lay["marker_click_order"],
        "markers_px": {k: [round(float(v[0]), 1), round(float(v[1]), 1)] for k, v in clicks.items()},
        "cells": cell_boxes(clicks, width, height, lay),
    }


def fixture_path(name: str) -> Path:
    if not NAME_RE.match(name):
        raise ValueError("Fixture name may only use letters, digits, _ and - (max 64).")
    return SAMPLES_DIR / f"fixture_{name}.json"
