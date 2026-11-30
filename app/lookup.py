"""Texture lookup: rank every block's flat 16x16 texture by distance to a screenshot crop.

No API calls. Texture features are computed once and cached on disk in cache/ (git-ignored).

Texture handling (every case is explicit and listed by `texture_report()`):
- Only the 1,213 valid block IDs (filenames in the renders folder) are indexed. Texture files
  for other names (lava, water, copper golem statues) are listed as excluded, not dropped silently.
- Animation strips: 16 px wide and a whole number of 16 px frames tall. The first frame is used.
- Other non-16x16 textures (chests 14x15, decorated_pot 14x16, banners 20x40) are not animation
  strips. The whole image is resized to 16x16 with area averaging.
- Transparency: each pixel is weighted by alpha/255. Fully transparent pixels weigh 0 and are ignored.
- Game-tinted blocks: the game multiplies some textures by a biome or power colour. In this asset
  folder most of them already ship tinted (green grass, leaves, vines). A tinted block whose texture
  is grayscale here gets the tint in GRAYSCALE_TINTS applied; any other grayscale tinted texture is
  reported as untinted.

Distance functions (query = crop resized to 16x16 with area averaging, compared in Lab):
- "pixel": mean per-pixel Lab distance after matching mean brightness. Brightness is matched either
           by shifting L* ("lshift") or by an sRGB gain on the crop ("gain"): the game darkens a face by
           multiplying its colour, so the crop may only be brightened, by at most `gain_max`.
           `shift=1` also tries the texture moved by one texel in each direction (textures tile) and
           keeps the best, which absorbs grid misalignment of up to one texel.
- "hist":  distance between mean Lab colours (L* weighted by `l_weight`) plus `hist_weight` times a
           Lab histogram distance. Position-free, so it still works on crops that are not aligned to
           one block face. `match_brightness` applies the same gain as "pixel" first.
- "blend": per-query median-normalised mix of the two.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PIL import Image

from app import assets
from app.config import settings

FEATURE_VERSION = 2
SIZE = 16

# Blocks the game tints at render time (biome grass/foliage/water colour, redstone power).
TINTED_IN_GAME = (
    "grass_block", "short_grass", "tall_grass", "fern", "large_fern", "potted_fern", "bush",
    "sugar_cane", "vine", "lily_pad", "leaf_litter", "oak_leaves", "jungle_leaves", "acacia_leaves",
    "dark_oak_leaves", "mangrove_leaves", "birch_leaves", "spruce_leaves", "melon_stem",
    "pumpkin_stem", "attached_melon_stem", "attached_pumpkin_stem", "water_cauldron", "redstone_wire",
)
# Tint applied when the texture is grayscale in the asset folder. Redstone wire at power 0:
# red = 0.3, green = blue = 0 in the game's colour formula.
GRAYSCALE_TINTS = {"redstone_wire": (77, 0, 0)}

# Tuned on fixture 01 only by eval/lookup_eval.py (results in eval/LOOKUP.md). "hist" had the best
# strict recall@12 on fixture 01 and is the method the app and conditions D/E use.
PARAMS = {
    "pixel": {"brightness": "gain", "gain_max": 1.25, "shift": 1},
    "hist": {"l_weight": 2.0, "hist_weight": 320.0, "match_brightness": True, "gain_max": 2.0},
    "blend": {"pixel_share": 0.1},  # blends the "pixel" and "hist" settings above
}
DEFAULT_METHOD = "hist"

LUMA = np.array([0.2126, 0.7152, 0.0722])  # sRGB-value luminance weights

# Histogram bins: L* centred on the texture mean, and a*, b* absolute.
HIST_BINS = 12
HIST_RANGES = ((-50.0, 50.0), (-60.0, 80.0), (-60.0, 100.0))


# ---------- colour ----------

def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """(..., 3) sRGB 0-255 -> CIE Lab (D65)."""
    c = rgb.astype(np.float64) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > (6 / 29) ** 3, np.cbrt(xyz), xyz / (3 * (6 / 29) ** 2) + 4 / 29)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], axis=-1)


def _soft_hist(values: np.ndarray, weights: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Weighted histogram with linear interpolation between neighbouring bins. Rows sum to 1."""
    pos = np.clip((values - lo) / (hi - lo) * HIST_BINS - 0.5, 0, HIST_BINS - 1)
    i0 = np.floor(pos).astype(int)
    i1 = np.minimum(i0 + 1, HIST_BINS - 1)
    f = pos - i0
    n_rows = values.shape[0]
    row_offset = (np.arange(n_rows) * HIST_BINS)[:, None]
    out = np.zeros(n_rows * HIST_BINS)
    np.add.at(out, (i0 + row_offset).ravel(), ((1 - f) * weights).ravel())
    np.add.at(out, (i1 + row_offset).ravel(), (f * weights).ravel())
    out = out.reshape(n_rows, HIST_BINS)
    s = out.sum(-1, keepdims=True)
    return out / np.where(s > 0, s, 1)


def _histograms(lab: np.ndarray, w: np.ndarray, mean_l: np.ndarray) -> np.ndarray:
    """lab (N,256,3), w (N,256), mean_l (N,) -> (N, 3*HIST_BINS)."""
    chans = [lab[..., 0] - mean_l[:, None], lab[..., 1], lab[..., 2]]
    return np.concatenate([_soft_hist(c, w, *rng) for c, rng in zip(chans, HIST_RANGES)], axis=-1)


# ---------- texture loading ----------

def load_texture(block_id: str) -> tuple[np.ndarray | None, dict]:
    """16x16 RGBA float array (or None) plus notes on how the file was handled."""
    path = assets.texture_path(block_id)
    notes: dict = {}
    if not path.is_file():
        notes["missing"] = True
        return None, notes
    img = Image.open(path).convert("RGBA")
    w, h = img.size
    notes["size"] = [w, h]
    if w == SIZE and h > SIZE and h % SIZE == 0:
        notes["animation_frames"] = h // SIZE
        img = img.crop((0, 0, SIZE, SIZE))
    elif (w, h) != (SIZE, SIZE):
        notes["resized_from"] = [w, h]
        img = img.resize((SIZE, SIZE), Image.BOX)
    arr = np.asarray(img, dtype=np.float64).copy()
    alpha = arr[..., 3]
    if not (alpha > 0).any():
        notes["fully_transparent"] = True
        return None, notes
    rgb = arr[..., :3][alpha > 0]
    gray = bool(np.all(rgb.max(-1) - rgb.min(-1) <= 3))
    notes["grayscale"] = gray
    if block_id in TINTED_IN_GAME:
        if gray and block_id in GRAYSCALE_TINTS:
            arr[..., :3] *= np.array(GRAYSCALE_TINTS[block_id]) / 255.0
            notes["tint_applied"] = list(GRAYSCALE_TINTS[block_id])
        elif gray:
            notes["tinted_in_game_but_untinted_here"] = True
        else:
            notes["tinted_in_game_already_coloured"] = True
    if 0 < (alpha < 255).sum():
        notes["transparent_pixels"] = int((alpha == 0).sum())
        notes["partial_alpha_pixels"] = int(((alpha > 0) & (alpha < 255)).sum())
    return arr, notes


def _fingerprint() -> str:
    h = hashlib.sha256(f"v{FEATURE_VERSION}|{HIST_BINS}|{HIST_RANGES}|{GRAYSCALE_TINTS}".encode())
    for bid in assets.block_ids():
        p = assets.texture_path(bid)
        st = p.stat() if p.is_file() else None
        h.update(f"{bid}:{st.st_size if st else -1}:{st.st_mtime_ns if st else -1};".encode())
    return h.hexdigest()


@dataclass
class TextureIndex:
    ids: list[str]
    lab: np.ndarray        # (N, 256, 3)
    weight: np.ndarray     # (N, 256), alpha / 255
    mean_lab: np.ndarray   # (N, 3), alpha-weighted
    mean_luma: np.ndarray  # (N,), alpha-weighted luminance of the sRGB values
    hist: np.ndarray       # (N, 3*HIST_BINS)
    group: np.ndarray      # (N,) identical-texture group number
    notes: dict

    @property
    def n(self) -> int:
        return len(self.ids)


def _build() -> TextureIndex:
    ids, labs, weights, lumas, groups, notes = [], [], [], [], [], {}
    group_of: dict[bytes, int] = {}
    for bid in assets.block_ids():
        arr, note = load_texture(bid)
        notes[bid] = note
        if arr is None:
            continue
        key = arr.astype(np.uint8).tobytes()
        groups.append(group_of.setdefault(key, len(group_of)))
        ids.append(bid)
        labs.append(srgb_to_lab(arr[..., :3]).reshape(-1, 3))
        weights.append((arr[..., 3] / 255.0).reshape(-1))
        lumas.append((arr[..., :3] @ LUMA).reshape(-1))
    lab, w = np.stack(labs), np.stack(weights)
    mean_luma = (np.stack(lumas) * w).sum(1) / w.sum(1)
    mean_lab = (lab * w[..., None]).sum(1) / w.sum(1, keepdims=True)
    hist = _histograms(lab, w, mean_lab[:, 0])
    return TextureIndex(ids, lab, w, mean_lab, mean_luma, hist, np.array(groups), notes)


@lru_cache(maxsize=1)
def index() -> TextureIndex:
    """Load the feature cache from cache/texture_features.npz, rebuilding if any texture changed."""
    path = settings.cache_dir / "texture_features.npz"
    fp = _fingerprint()
    if path.is_file():
        z = np.load(path, allow_pickle=False)
        if str(z["fingerprint"]) == fp:
            return TextureIndex([str(i) for i in z["ids"]], z["lab"], z["weight"], z["mean_lab"], z["mean_luma"], z["hist"],
                                z["group"], json.loads(str(z["notes"])))
    idx = _build()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("texture_features.tmp.npz")
    np.savez_compressed(tmp, fingerprint=fp, ids=np.array(idx.ids), lab=idx.lab, weight=idx.weight,
                        mean_lab=idx.mean_lab, mean_luma=idx.mean_luma, hist=idx.hist, group=idx.group, notes=json.dumps(idx.notes))
    tmp.replace(path)
    return idx


# ---------- query ----------

def query_rgb(crop: Image.Image) -> np.ndarray:
    """Crop -> 16x16 with area averaging -> (256, 3) sRGB values 0-255."""
    small = crop.convert("RGB").resize((SIZE, SIZE), Image.BOX)
    return np.asarray(small, dtype=np.float64).reshape(-1, 3)


def _gain_matched_lab(q: np.ndarray, idx: TextureIndex, gain_max: float) -> np.ndarray:
    """Query brightened per texture to that texture's mean luminance, gain clipped to [1, gain_max].
    Returns (N, 256, 3) Lab."""
    wsum = idx.weight.sum(1)
    q_luma = (idx.weight @ (q @ LUMA)) / wsum          # query luminance over the texture's opaque pixels
    k = np.clip(idx.mean_luma / np.maximum(q_luma, 1e-6), 1.0, gain_max)
    return srgb_to_lab(np.clip(q[None] * k[:, None, None], 0, 255))


def _shifted(arr: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """Roll (N, 256, ...) texture arrays by whole texels on the 16x16 grid."""
    if dy == dx == 0:
        return arr
    grid = arr.reshape(arr.shape[0], SIZE, SIZE, *arr.shape[2:])
    return np.roll(grid, (dy, dx), axis=(1, 2)).reshape(arr.shape)


def dist_pixel(q: np.ndarray, idx: TextureIndex, brightness: str = "gain", gain_max: float = 2.0,
               shift: int = 0, _matched: np.ndarray | None = None) -> np.ndarray:
    w = idx.weight
    wsum = w.sum(1)
    if brightness == "gain":
        qm = _gain_matched_lab(q, idx, gain_max) if _matched is None else _matched
    elif brightness == "lshift":
        ql = srgb_to_lab(q)
        qm = np.repeat(ql[None], idx.n, axis=0)
        qm[..., 0] += (idx.mean_lab[:, 0] - (w @ ql[:, 0]) / wsum)[:, None]
    else:
        raise ValueError(f"unknown brightness matching {brightness!r}")
    best = None
    for dy in range(-shift, shift + 1):
        for dx in range(-shift, shift + 1):
            tl, tw = _shifted(idx.lab, dy, dx), _shifted(w, dy, dx)
            d = (np.linalg.norm(qm - tl, axis=-1) * tw).sum(1) / wsum
            best = d if best is None else np.minimum(best, d)
    return best


def hist_parts(q: np.ndarray, idx: TextureIndex, match_brightness: bool = False, gain_max: float = 2.0,
               _matched: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(mean L* difference, mean a*b* distance, histogram distance), each (N,)."""
    if match_brightness:
        qm = _matched if _matched is not None else _gain_matched_lab(q, idx, gain_max)
        qmean = qm.mean(1)                                                     # (N, 3)
        qh = _histograms(qm, np.ones(qm.shape[:2]), qmean[:, 0])               # (N, 3*BINS)
    else:
        ql = srgb_to_lab(q)
        qmean = ql.mean(0)[None]
        qh = _histograms(ql[None], np.ones((1, ql.shape[0])), qmean[:, 0])
    dm = idx.mean_lab - qmean
    # Total-variation distance per channel (0-1 each), summed over the 3 channels.
    dh = 0.5 * np.abs(idx.hist - qh).reshape(idx.n, 3, HIST_BINS).sum(-1).sum(-1)
    return np.abs(dm[:, 0]), np.linalg.norm(dm[:, 1:], axis=1), dh


def combine_hist(parts: tuple[np.ndarray, np.ndarray, np.ndarray], l_weight: float, hist_weight: float
                 ) -> np.ndarray:
    d_l, d_ab, d_h = parts
    return np.sqrt((l_weight * d_l) ** 2 + d_ab ** 2) + hist_weight * d_h


def dist_hist(q: np.ndarray, idx: TextureIndex, l_weight: float, hist_weight: float,
              match_brightness: bool = False, gain_max: float = 2.0,
              _matched: np.ndarray | None = None) -> np.ndarray:
    return combine_hist(hist_parts(q, idx, match_brightness, gain_max, _matched), l_weight, hist_weight)


def dist_blend(q: np.ndarray, idx: TextureIndex, pixel_share: float, pixel_params: dict | None = None,
               hist_params: dict | None = None) -> np.ndarray:
    pp = pixel_params or PARAMS["pixel"]
    hp = hist_params or PARAMS["hist"]
    a = dist_pixel(q, idx, **pp)
    b = dist_hist(q, idx, **hp)
    return pixel_share * a / np.median(a) + (1 - pixel_share) * b / np.median(b)


def distances(crop_or_rgb, method: str = DEFAULT_METHOD, params: dict | None = None) -> np.ndarray:
    """Distance from the crop to every indexed texture (aligned with index().ids)."""
    idx = index()
    q = crop_or_rgb if isinstance(crop_or_rgb, np.ndarray) else query_rgb(crop_or_rgb)
    p = PARAMS[method] if params is None else params
    if method == "pixel":
        return dist_pixel(q, idx, **p)
    if method == "hist":
        return dist_hist(q, idx, **p)
    if method == "blend":
        return dist_blend(q, idx, **p)
    raise ValueError(f"unknown lookup method {method!r}")


SHAPE_SUFFIXES = ("_slab", "_stairs", "_wall", "_fence", "_fence_gate", "_button", "_pressure_plate",
                  "_sign", "_hanging_sign", "_shelf", "_door", "_trapdoor", "_pane", "_carpet")
LOOKALIKE_PREFIXES = ("infested_", "waxed_", "potted_", "petrified_")


def tie_order(block_id: str) -> tuple:
    """Order among identical textures: full blocks before shape variants and look-alike prefixes,
    then shortest ID (oak_planks before oak_stairs and oak_sign; stone before infested_stone)."""
    variant = block_id.endswith(SHAPE_SUFFIXES) or block_id.startswith(LOOKALIKE_PREFIXES)
    return (variant, len(block_id), block_id)


@lru_cache(maxsize=1)
def _tie_rank() -> np.ndarray:
    ids = index().ids
    order = sorted(range(len(ids)), key=lambda i: tie_order(ids[i]))
    r = np.empty(len(ids), dtype=int)
    r[order] = np.arange(len(ids))
    return r


def rank(d: np.ndarray, dedupe: bool = True, k: int | None = None) -> list[tuple[str, float]]:
    """Sort by distance (nearest first). Identical textures tie exactly and are ordered by tie_order().
    dedupe=True keeps one ID per identical-texture group. k stops after k entries."""
    idx = index()
    order = np.lexsort((_tie_rank(), np.round(d, 9)))
    out, seen = [], set()
    for i in order:
        if dedupe:
            g = int(idx.group[i])
            if g in seen:
                continue
            seen.add(g)
        out.append((idx.ids[i], float(d[i])))
        if k is not None and len(out) >= k:
            break
    return out


def lookup(crop: Image.Image, k: int = 10, method: str = DEFAULT_METHOD, dedupe: bool = True
           ) -> list[tuple[str, float]]:
    """Top-k (block_id, distance), nearest first."""
    return rank(distances(crop, method), dedupe, k)


def same_texture(a: str, b: str) -> bool:
    idx = index()
    try:
        return int(idx.group[idx.ids.index(a)]) == int(idx.group[idx.ids.index(b)])
    except ValueError:
        return a == b


# ---------- report ----------

def texture_report() -> dict:
    """Every special case, by name. Nothing is excluded without being listed here."""
    idx = index()
    notes = idx.notes
    valid = set(assets.block_ids())
    extra = sorted(p.stem for p in settings.textures_dir.glob("*.png") if p.stem not in valid)
    groups: dict[int, list[str]] = {}
    for bid, g in zip(idx.ids, idx.group):
        groups.setdefault(int(g), []).append(bid)
    shared = sorted((sorted(v, key=tie_order) for v in groups.values() if len(v) > 1),
                    key=lambda v: v[0])
    return {
        "indexed": idx.n,
        "valid_block_ids": len(valid),
        "texture_files": len(list(settings.textures_dir.glob("*.png"))),
        "excluded_not_a_valid_block_id": extra,
        "excluded_missing_texture": sorted(b for b, n in notes.items() if n.get("missing")),
        "excluded_fully_transparent": sorted(b for b, n in notes.items() if n.get("fully_transparent")),
        "animation_strips_first_frame_used": sorted(f"{b} ({n['animation_frames']} frames)"
                                                    for b, n in notes.items() if "animation_frames" in n),
        "non_square_resized_whole": sorted(f"{b} ({n['resized_from'][0]}x{n['resized_from'][1]})"
                                           for b, n in notes.items() if "resized_from" in n),
        "with_transparent_pixels": sorted(b for b, n in notes.items() if n.get("transparent_pixels")),
        "grayscale_textures": sorted(b for b, n in notes.items() if n.get("grayscale")),
        "tinted_in_game_grayscale_here_tint_applied": sorted(b for b, n in notes.items() if "tint_applied" in n),
        "tinted_in_game_grayscale_here_untinted": sorted(b for b, n in notes.items()
                                                         if n.get("tinted_in_game_but_untinted_here")),
        "tinted_in_game_already_coloured_here": sorted(b for b, n in notes.items()
                                                       if n.get("tinted_in_game_already_coloured")),
        "tinted_in_game_no_texture_file": sorted(b for b in TINTED_IN_GAME if b not in notes),
        "distinct_textures": len(groups),
        "identical_texture_groups": shared,
    }
