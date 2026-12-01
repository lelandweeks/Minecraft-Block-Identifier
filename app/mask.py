"""Foreground mask: which pixels of a user's box belong to the block, and which are background. No API calls.

1. The box is area-averaged to GRID x GRID and its pixels are clustered by colour (k-means in Lab, k = 3).
   Clusters whose centres are closer than MERGE_DE are merged (one texture's light and dark tones), so 1 to 3
   groups remain.
2. The block is the group that dominates the centre window of the box.
3. Background is any other group that forms a solid patch touching the box edge: the group's pixels are opened
   (eroded, then dilated, by OPEN_PX grid pixels, about one texel), and the opened patches that touch the edge
   must cover at least BG_MIN_AREA of the box. Those patches are the background. Thin or small parts of another
   colour (plank grain, stem veins, ore spots) do not survive the opening and stay block.
Nothing assumes the background is dark: on the shape wall it is a black backdrop, in a real build it is sky or
other blocks. These constants were set by looking at mask pictures of shape-wall cells and fixture-01 tiles,
not by maximising a score.

Why not "background = the group with more border share than centre share": on a stairs or slab cell the
backdrop fills a corner or a half of the box, so it is as common in the centre as on the border; what marks it
is that it is a different colour from the block and forms one large patch that touches the edge.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

from app import lookup

GRID = 32
K = 3
MERGE_DE = 15.0        # groups closer than this (Lab Delta E) are one group
CENTRE = (0.3, 0.7)    # centre window, as a share of the box side
BG_MIN_AREA = 0.10     # a background group's solid edge-touching patches cover at least this share of the box
OPEN_PX = 2            # opening radius in grid pixels (GRID 32 over one block face = 2 pixels per texel)
ITERS = 15


@dataclass
class Mask:
    block: np.ndarray        # (GRID, GRID) bool: block pixels
    rgb: np.ndarray          # (GRID, GRID, 3) float sRGB of the grid
    fill: float              # share of the box that is block
    region: float            # share of the box covered by the largest 4-connected block region
    region_mask: np.ndarray  # (GRID, GRID) bool: that region
    background: bool         # a background group was found (otherwise every pixel is block)
    n_groups: int

    def to_json(self) -> dict:
        return {"fill": round(self.fill, 3), "region": round(self.region, 3), "background_found": self.background,
                "groups": self.n_groups}


def _kmeans(lab: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
    """Deterministic k-means: centres start at luminance quantiles."""
    order = np.argsort(lab[:, 0])
    centres = np.stack([lab[order[int(q * (len(lab) - 1))]] for q in np.linspace(0.1, 0.9, k)])
    lab_of = np.zeros(len(lab), int)
    for _ in range(ITERS):
        d = ((lab[:, None, :] - centres[None]) ** 2).sum(-1)
        lab_of = d.argmin(1)
        new = np.stack([lab[lab_of == i].mean(0) if (lab_of == i).any() else centres[i] for i in range(k)])
        if np.allclose(new, centres):
            break
        centres = new
    return lab_of, centres


def _merge(labels: np.ndarray, centres: np.ndarray) -> np.ndarray:
    """Merge clusters whose centres are within MERGE_DE (union-find over pairs)."""
    k = len(centres)
    parent = list(range(k))

    def find(i):
        while parent[i] != i:
            i = parent[i]
        return i
    for i in range(k):
        for j in range(i + 1, k):
            if np.linalg.norm(centres[i] - centres[j]) < MERGE_DE:
                parent[find(j)] = find(i)
    roots = sorted({find(i) for i in range(k)})
    remap = {r: n for n, r in enumerate(roots)}
    return np.array([remap[find(i)] for i in labels])


def components(m: np.ndarray) -> tuple[np.ndarray, int]:
    """4-connected components of a 2-D bool array: (labels 1..n, 0 = off), n."""
    H, W = m.shape
    lab = np.zeros(m.shape, int)
    n = 0
    for y0, x0 in zip(*np.nonzero(m)):
        if lab[y0, x0]:
            continue
        n += 1
        lab[y0, x0] = n
        stack = [(y0, x0)]
        while stack:
            y, x = stack.pop()
            for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= ny < H and 0 <= nx < W and m[ny, nx] and not lab[ny, nx]:
                    lab[ny, nx] = n
                    stack.append((ny, nx))
    return lab, n


def largest_region(m: np.ndarray) -> np.ndarray:
    lab, n = components(m)
    if not n:
        return m.copy()
    sizes = np.bincount(lab.ravel())[1:]
    return lab == (int(sizes.argmax()) + 1)


def _shift_and(m: np.ndarray, r: int, fill: bool) -> np.ndarray:
    """Erode (fill=True: outside counts as on) with a (2r+1) square."""
    p = np.pad(m, r, constant_values=fill)
    out = np.ones_like(m)
    H, W = m.shape
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out &= p[r + dy:r + dy + H, r + dx:r + dx + W]
    return out


def opening(m: np.ndarray, r: int) -> np.ndarray:
    """Morphological opening with a (2r+1) square; the box edge counts as part of the patch, so a patch that runs
    off the edge is not eaten from that side."""
    eroded = _shift_and(m, r, True)
    return ~_shift_and(~eroded, r, False) & m


def edge_patches(m: np.ndarray) -> np.ndarray:
    """The components of m that touch the edge."""
    lab, n = components(m)
    if not n:
        return m.copy()
    edge = set(np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]])) - {0}
    return np.isin(lab, list(edge)) if edge else np.zeros_like(m)


def centre_window(n: int = GRID) -> np.ndarray:
    c = (np.arange(n) + 0.5) / n
    inside = (c >= CENTRE[0]) & (c <= CENTRE[1])
    return inside[:, None] & inside[None, :]


def foreground(crop: Image.Image) -> Mask:
    rgb = np.asarray(crop.convert("RGB").resize((GRID, GRID), Image.BOX), dtype=np.float64)
    lab = lookup.srgb_to_lab(rgb).reshape(-1, 3)
    labels, centres = _kmeans(lab, K)
    groups = _merge(labels, centres).reshape(GRID, GRID)
    n = int(groups.max()) + 1
    centre = centre_window()
    block_g = int(np.argmax([(groups[centre] == g).mean() for g in range(n)]))
    background = np.zeros((GRID, GRID), bool)
    for g in range(n):
        if g == block_g:
            continue
        patch = edge_patches(opening(groups == g, OPEN_PX))
        if patch.mean() >= BG_MIN_AREA:
            background |= patch
    block = ~background
    found = bool(background.any())
    region_mask = largest_region(block) if found else block
    return Mask(block, rgb, float(block.mean()), float(region_mask.mean()), region_mask, found, n)
