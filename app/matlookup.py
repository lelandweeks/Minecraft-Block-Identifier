"""Material lookup: rank materials (texture families, data/block_shapes.json) against a crop. No API calls.

Index: one entry per material. Each material holds every DISTINCT face texture of the material's own
block and of its shape variants (oak_planks also holds oak_door_bottom and oak_trapdoor; oak_log holds
oak_log and oak_log_top). Which faces a block has comes from palette-data's blocks.json; the face PNGs
are read at runtime from FACE_TEXTURES_DIR and never copied into this repo. faces="base" keeps only the
material block's own stored side face (the old one-texture-per-block behaviour), for comparison.

Score per face (lower = closer):
    colour  = mean Lab + Lab histogram distance (app/lookup.py "hist", after brightening the crop to
              the face's mean brightness), on the crop's inner window
    pattern = 1 - best normalised cross-correlation of luminance over shifts and the 8 square
              symmetries (app/pattern.py)
    score   = w * colour / median(colour) + (1 - w) * pattern / median(pattern)
A material's distance is its smallest face score; the face that gave it is reported.

Foreground mask (app/mask.py, on by default): the box is split into block and background pixels first.
    - colour is scored on block pixels only (inside the margin window when enough block pixels are there,
      otherwise every block pixel of the box);
    - pattern is used only when the box is roughly square (long side <= ASPECT_LIMIT x short side) and the
      largest contiguous block region covers at least MIN_REGION of the box; NCC then compares only that
      region's pixels inside the margin window. Otherwise the box is scored on colour only.
When the mask finds no background, the scores are exactly the unmasked ones (below).

Unmasked (mask=False, the PR #3 behaviour): when the box is clearly not one face (long side > ASPECT_LIMIT x
short side, or the shape is not a full cube), pattern is skipped and colour is scored on every pixel of the box.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
from PIL import Image

from app import lookup, mask as fgmask, pattern, shapes
from app.config import settings

FEATURE_VERSION = 3
SIZE = 16

# Tuned on fixture 01 only in PR #3 (eval/material_lookup_eval.py; removed in the cleanup, git tag pre-cleanup). Rotations and
# mirror images are off since PR #4 (a block face in a screenshot is never rotated or mirrored relative to its
# texture in a way the tuning sets reward; with them off the fixtures drop by at most one tile, PR #4).
PARAMS = {"w_colour": 0.8, "margin": 4.0, "max_shift": 3.0, "dihedral": False, "sub": 4, "resize": "box",
          "l_weight": lookup.PARAMS["hist"]["l_weight"], "hist_weight": lookup.PARAMS["hist"]["hist_weight"],
          "gain_max": lookup.PARAMS["hist"]["gain_max"]}
ASPECT_LIMIT = 1.5
FALLBACK_PIXELS = 1024  # colour-only: the box is resized (aspect kept) to about this many pixels
# Masked lookup. Set before any score was seen (not tuned): pattern needs a contiguous block region of at least
# MIN_REGION of the box (a slab or a wall post fills about half, a fence post about a quarter); colour uses the
# margin window's block pixels when they fill at least MIN_WINDOW_BLOCK of the window.
MIN_REGION = 0.45
MIN_WINDOW_BLOCK = 0.25
# The margin window already leaves out the box's outer 4 texels, where a neighbouring block leaks into an offset
# crop. When the mask's background stays out there (the window is at least WINDOW_CLEAN block), the unmasked
# scores are used. Added after the first masked run lowered fixture 02 top-1 by 2 tiles; set on fixture 01, where
# masking edge-only background lost the observer (its own dark top band was taken for background).
WINDOW_CLEAN = 0.9


# ---------- faces ----------

def _load_face(path) -> np.ndarray:
    img = Image.open(path).convert("RGBA")
    w, h = img.size
    if w == SIZE and h > SIZE and h % SIZE == 0:
        img = img.crop((0, 0, SIZE, SIZE))           # animation strip: first frame
    elif (w, h) != (SIZE, SIZE):
        img = img.resize((SIZE, SIZE), Image.BOX)
    return np.asarray(img, dtype=np.float64).copy()


def face_label(directions: list[str], selected: bool, block_id: str, material: str) -> str:
    """'side face', 'top face', ... ; faces taken from a shape variant name the variant."""
    d = set(directions)
    if block_id != material:
        return f"{block_id} texture"
    if d == {"up", "down", "north", "south", "east", "west"}:
        return "all faces"
    if d <= {"up", "down"}:
        return {frozenset({"up"}): "top face", frozenset({"down"}): "bottom face"}.get(frozenset(d), "top/bottom face")
    if d == {"north"}:
        return "front face"
    return "side face"


@lru_cache(maxsize=1)
def _blocks_json() -> dict[str, list[dict]]:
    settings.require_faces()
    data = json.loads(settings.blocks_json.read_text())
    return {b["id"]: b["faces"] for b in data["blocks"]}


def face_list(faces: str = "all") -> list[dict]:
    """[{material, block_id, face, label, file}] in a fixed order; distinct textures per material."""
    bj = _blocks_json()
    out = []
    for mat in shapes.materials():
        members = shapes.members()[mat] if faces == "all" else [mat]
        for bid in members:
            # Stored (side) face first, so it is the one kept when two faces are pixel-identical (quartz_block).
            for f in sorted(bj.get(bid, []), key=lambda f: not f["selected"]):
                if faces == "base" and not f["selected"]:
                    continue
                out.append({"material": mat, "block_id": bid, "face": f["name"], "file": f["textureFile"],
                            "label": face_label(f["directions"], f["selected"], bid, mat),
                            "own": bid == mat and f["selected"]})   # the material block's own stored face
    return out


@dataclass
class MaterialIndex:
    faces: list[dict]
    tex: lookup.TextureIndex      # colour features, one row per face
    material: np.ndarray          # (n_faces,) material number
    materials: list[str]
    lum: np.ndarray               # (n_faces, 16, 16)
    group: np.ndarray             # (n_faces,) identical-texture group (same pixels = same group)
    banks: dict = field(default_factory=dict)

    def bank(self, sub: int, dihedral: bool) -> pattern.TextureBank:
        if (sub, dihedral) not in self.banks:
            self.banks[(sub, dihedral)] = pattern.build_bank(self.lum, sub, dihedral)
        return self.banks[(sub, dihedral)]


def _fingerprint(faces: str) -> str:
    h = hashlib.sha256(f"v{FEATURE_VERSION}|{faces}|{lookup.HIST_BINS}|{lookup.HIST_RANGES}".encode())
    h.update(shapes.TABLE_PATH.read_bytes())
    st = settings.blocks_json.stat()
    h.update(f"{st.st_size}:{st.st_mtime_ns}".encode())
    for p in sorted(settings.face_textures_dir.glob("*.png")):
        s = p.stat()
        h.update(f"{p.name}:{s.st_size}:{s.st_mtime_ns};".encode())
    return h.hexdigest()


def _build(faces: str) -> tuple[list[dict], np.ndarray]:
    raw = face_list(faces)
    kept, arrs, seen = [], [], set()
    for f in raw:
        arr = _load_face(settings.face_textures_dir / f["file"])
        if not (arr[..., 3] > 0).any():
            continue
        key = (f["material"], arr.astype(np.uint8).tobytes())
        if key in seen:                       # same texture twice in one material (stairs = planks)
            continue
        seen.add(key)
        kept.append(f)
        arrs.append(arr)
    return kept, np.stack(arrs)


@lru_cache(maxsize=2)
def index(faces: str = "all") -> MaterialIndex:
    """Face features, cached in cache/material_faces_<faces>.npz (rebuilt when any input changes)."""
    path = settings.cache_dir / f"material_faces_{faces}.npz"
    fp = _fingerprint(faces)
    rgba = None
    if path.is_file():
        z = np.load(path, allow_pickle=False)
        if str(z["fingerprint"]) == fp:
            flist, rgba = json.loads(str(z["faces"])), z["rgba"]
    if rgba is None:
        flist, rgba = _build(faces)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.stem + ".tmp.npz")
        np.savez_compressed(tmp, fingerprint=fp, faces=json.dumps(flist), rgba=rgba)
        tmp.replace(path)
    labs = lookup.srgb_to_lab(rgba[..., :3]).reshape(len(flist), -1, 3)
    w = (rgba[..., 3] / 255.0).reshape(len(flist), -1)
    lum_rgb = (rgba[..., :3] @ lookup.LUMA).reshape(len(flist), -1)
    mean_luma = (lum_rgb * w).sum(1) / w.sum(1)
    mean_lab = (labs * w[..., None]).sum(1) / w.sum(1, keepdims=True)
    hist = lookup._histograms(labs, w, mean_lab[:, 0])
    tex = lookup.TextureIndex([f["face"] for f in flist], labs, w, mean_lab, mean_luma, hist,
                              np.arange(len(flist)), {})
    mats = sorted({f["material"] for f in flist})
    mnum = {m: i for i, m in enumerate(mats)}
    _, group = np.unique(rgba.astype(np.uint8).reshape(len(flist), -1), axis=0, return_inverse=True)
    return MaterialIndex(flist, tex, np.array([mnum[f["material"]] for f in flist]), mats,
                         pattern.luminance(rgba), group.reshape(-1))


# ---------- distances ----------

def colour_dist(q: np.ndarray, idx: MaterialIndex, l_weight: float, hist_weight: float, gain_max: float) -> np.ndarray:
    """q: (P, 3) sRGB pixels in any arrangement. Per face: brighten q to the face's mean luminance
    (gain in [1, gain_max]: shading only darkens), then mean-Lab + histogram distance."""
    t = idx.tex
    q_luma = max(float((q @ lookup.LUMA).mean()), 1e-6)
    k = np.clip(t.mean_luma / q_luma, 1.0, gain_max)
    qm = lookup.srgb_to_lab(np.clip(q[None] * k[:, None, None], 0, 255))       # (n, P, 3)
    return lookup.dist_hist(None, t, l_weight, hist_weight, match_brightness=True, gain_max=gain_max, _matched=qm)


def _inner(crop: Image.Image, margin: float) -> Image.Image:
    """Drop `margin` texels (crop side / 16) from every side."""
    w, h = crop.size
    mx, my = round(w * margin / SIZE), round(h * margin / SIZE)
    return crop.crop((mx, my, w - mx, h - my)) if w - 2 * mx >= 4 and h - 2 * my >= 4 else crop


def colour_query(crop: Image.Image, margin: float) -> np.ndarray:
    """One-face colour query: the crop's inner window (margin dropped), area-averaged to 16x16 -> (256, 3)."""
    inner = _inner(crop.convert("RGB"), margin)
    return np.asarray(inner.resize((SIZE, SIZE), Image.BOX), dtype=np.float64).reshape(-1, 3)


def fallback_query(crop: Image.Image) -> np.ndarray:
    """Colour-only query: every pixel of the box, area-averaged to about FALLBACK_PIXELS, aspect kept."""
    w, h = crop.size
    f = min(1.0, (FALLBACK_PIXELS / max(w * h, 1)) ** 0.5)
    small = crop.convert("RGB").resize((max(1, round(w * f)), max(1, round(h * f))), Image.BOX)
    return np.asarray(small, dtype=np.float64).reshape(-1, 3)


def face_scores(crop: Image.Image, idx: MaterialIndex, p: dict) -> dict:
    """Per-face colour, pattern and combined score for a one-face crop."""
    col = colour_dist(colour_query(crop, p["margin"]), idx, p["l_weight"], p["hist_weight"], p["gain_max"])
    pr = pattern.match(pattern.query_lum(crop, p["sub"], p["resize"]), idx.bank(p["sub"], p["dihedral"]),
                       p["margin"], p["max_shift"])
    pat = 1.0 - pr.score
    w = p["w_colour"]
    score = w * col / max(np.median(col), 1e-9) + (1 - w) * pat / max(np.median(pat), 1e-9)
    return {"colour": col, "pattern": pat, "score": score, "sym": pr.sym, "shift": pr.shift}


def colour_only_scores(crop: Image.Image, idx: MaterialIndex, p: dict) -> dict:
    col = colour_dist(fallback_query(crop), idx, p["l_weight"], p["hist_weight"], p["gain_max"])
    return {"colour": col, "pattern": None, "score": col}


def is_one_face(size: tuple[int, int], shape: str | None = None) -> bool:
    w, h = size
    return max(w, h) <= ASPECT_LIMIT * max(1, min(w, h)) and (shape is None or shape in shapes.FULL)


_TIE: dict[int, np.ndarray] = {}


def _tie_rank(idx: MaterialIndex) -> np.ndarray:
    """(n_materials,) rank of each material under lookup.tie_order."""
    if id(idx) not in _TIE:
        # Full-cube materials first (cobblestone before lever, whose only listed face is cobblestone), then the
        # plain block before look-alikes and shorter IDs first (lookup.tie_order).
        order = sorted(range(len(idx.materials)), key=lambda i: (shapes.shape_of(idx.materials[i]) not in shapes.FULL,
                                                                  lookup.tie_order(idx.materials[i])))
        r = np.empty(len(order), dtype=int)
        r[order] = np.arange(len(order))
        _TIE[id(idx)] = r
    return _TIE[id(idx)]


def rank_materials(score: np.ndarray, idx: MaterialIndex, k: int | None = None) -> list[tuple[str, float, int]]:
    """(material, distance, best face row) nearest first: each material's smallest face score over the face
    textures not already claimed by a better-ranked material. Materials with no unclaimed face are left out."""
    n = len(idx.materials)
    best = np.full(n, np.inf)
    arg = np.full(n, -1)
    # Identical textures tie exactly (stone_bricks / infested_stone_bricks, copper_block / waxed_copper_block):
    # ties go to full cubes, then the plain block (see _tie_rank).
    own = np.array([not f["own"] for f in idx.faces])
    # Exact ties: a material's own stored face first (oak_planks before bookshelf, whose top face is the same
    # texture), then full cubes and plain blocks (_tie_rank).
    order = np.lexsort((_tie_rank(idx)[idx.material], own, np.round(score, 9)))
    claimed = set()
    # A face texture belongs to the first material that reaches it; a material enters the ranking with its best
    # face that no earlier material has claimed. So pixel-identical twins (infested_cobblestone and lever's
    # cobblestone face, cartography_table's dark-oak-planks bottom) do not crowd the list, as in the old lookup.
    for i in order:
        m, g = idx.material[i], int(idx.group[i])
        if g in claimed:
            continue
        claimed.add(g)          # claimed even when m is already placed: its other faces are its own too
        if arg[m] < 0:
            arg[m], best[m] = i, score[i]
    mats = np.lexsort((_tie_rank(idx), np.round(best, 9)))
    out = [(idx.materials[m], float(best[m]), int(arg[m])) for m in mats if arg[m] >= 0]
    return out[:k] if k else out


# ---------- masked scores ----------

def _erode1(m: np.ndarray) -> np.ndarray:
    """Drop pixels on the block/background boundary (area-averaged grid pixels there mix both)."""
    p = np.pad(m, 1, constant_values=True)
    return m & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]


def _grid_window(margin: float) -> np.ndarray:
    return pattern.window(fgmask.GRID, fgmask.GRID // SIZE, margin)


def masked_colour_query(m: fgmask.Mask, margin: float) -> np.ndarray:
    """Block pixels of the mask grid: those inside the margin window when enough are there, else all of them."""
    blk = _erode1(m.block)
    if blk.sum() < 16:
        blk = m.block
    win = _grid_window(margin)
    sel = blk & win
    if sel.sum() < MIN_WINDOW_BLOCK * win.sum():
        sel = blk
    return m.rgb[sel].reshape(-1, 3)


def masked_face_scores(crop: Image.Image, m: fgmask.Mask, idx: MaterialIndex, p: dict) -> dict:
    """face_scores() on block pixels only: colour from masked_colour_query, NCC over the largest block region
    inside the margin window (or the whole region if too little of it is inside the window)."""
    col = colour_dist(masked_colour_query(m, p["margin"]), idx, p["l_weight"], p["hist_weight"], p["gain_max"])
    L, sub = SIZE * p["sub"], p["sub"]
    up = L // fgmask.GRID
    region = np.repeat(np.repeat(m.region_mask, up, 0), up, 1)
    win = pattern.window(L, sub, p["margin"])
    pm = region & win
    if pm.sum() < 0.5 * win.sum():
        pm = region & pattern.window(L, sub, 1.0)
    pr = pattern.match(pattern.query_lum(crop, sub, p["resize"]), idx.bank(sub, p["dihedral"]),
                       p["margin"], p["max_shift"], mask=pm)
    pat = 1.0 - pr.score
    w = p["w_colour"]
    score = w * col / max(np.median(col), 1e-9) + (1 - w) * pat / max(np.median(pat), 1e-9)
    return {"colour": col, "pattern": pat, "score": score, "sym": pr.sym, "shift": pr.shift}


def masked_colour_only_scores(m: fgmask.Mask, idx: MaterialIndex, p: dict) -> dict:
    blk = _erode1(m.block)
    q = m.rgb[blk if blk.sum() >= 16 else m.block].reshape(-1, 3)
    col = colour_dist(q, idx, p["l_weight"], p["hist_weight"], p["gain_max"])
    return {"colour": col, "pattern": None, "score": col}


def masked_scores(crop: Image.Image, idx: MaterialIndex, p: dict) -> tuple[dict, str, fgmask.Mask]:
    """(scores, mode, mask) for the masked lookup."""
    m = fgmask.foreground(crop)
    square = max(crop.size) <= ASPECT_LIMIT * max(1, min(crop.size))
    if square and m.region >= MIN_REGION:
        if not m.background or m.block[_grid_window(p["margin"])].mean() >= WINDOW_CLEAN:
            return face_scores(crop, idx, p), "colour+pattern", m
        return masked_face_scores(crop, m, idx, p), "colour+pattern on block pixels", m
    if not m.background:
        return colour_only_scores(crop, idx, p), "colour only (box is not one face)", m
    why = "box is not one face" if not square else "block region too small for pattern"
    return masked_colour_only_scores(m, idx, p), f"colour only on block pixels ({why})", m


def lookup_materials(crop: Image.Image, k: int = 10, shape: str | None = None, faces: str = "all",
                     params: dict | None = None, mask: bool = True, shape_filter: bool = False) -> dict:
    """Top-k materials for a crop. Returns {"mode", "mask", "top": [{material, distance, face, face_label}]}.
    mask=True (default): foreground mask, the shape is not used. mask=False: the PR #3 lookup, where a shape that
    is not a full cube switches to colour only over the whole box. shape_filter=True: when `shape` is one of
    shapes.BUILDING_SHAPES, materials whose blocks are all shape "other" are not candidates."""
    p = {**PARAMS, **(params or {})}
    idx = index(faces)
    m = None
    if mask:
        s, mode, m = masked_scores(crop, idx, p)
    else:
        one = is_one_face(crop.size, shape)
        s = face_scores(crop, idx, p) if one else colour_only_scores(crop, idx, p)
        mode = "colour+pattern" if one else "colour only (box is not one face)"
    if shape_filter and shape in shapes.BUILDING_SHAPES:
        drop = np.array([m in shapes.other_only() for m in idx.materials])[idx.material]
        top = [t for t in rank_materials(np.where(drop, np.inf, s["score"]), idx, None) if np.isfinite(t[1])][:k]
    else:
        top = rank_materials(s["score"], idx, k)
    return {"mode": mode, "mask": m.to_json() if m else None,
            "top": [{"material": mm, "distance": round(d, 4), "face": idx.faces[i]["face"],
                     "face_label": idx.faces[i]["label"], "from_block": idx.faces[i]["block_id"]}
                    for mm, d, i in top]}
