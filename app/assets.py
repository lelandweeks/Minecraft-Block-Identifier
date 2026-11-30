"""Block ID list, reference pictures, and look-alike selection.

All pictures are read from the local asset folders in config at runtime.
"""
from __future__ import annotations

import difflib
import hashlib
import math
from functools import lru_cache
from pathlib import Path

from PIL import Image

from app.config import settings

REF_SIZE = 128


@lru_cache(maxsize=1)
def block_ids() -> tuple[str, ...]:
    """Valid block IDs = filenames in the renders folder (sorted)."""
    settings.require_assets()
    return tuple(sorted(p.stem for p in settings.renders_dir.glob("*.png")))


@lru_cache(maxsize=1)
def block_id_set() -> frozenset[str]:
    return frozenset(block_ids())


def is_valid(block_id: str) -> bool:
    return block_id in block_id_set()


def render_path(block_id: str) -> Path:
    return settings.renders_dir / f"{block_id}.png"


def texture_path(block_id: str) -> Path:
    return settings.textures_dir / f"{block_id}.png"


def repair_id(raw: str) -> str | None:
    """Map a model-produced ID onto a valid one, or return None to drop it."""
    if not isinstance(raw, str):
        return None
    s = raw.strip().lower()
    if s.startswith("minecraft:"):
        s = s[len("minecraft:"):]
    s = s.removesuffix(".png").replace(" ", "_").replace("-", "_")
    if is_valid(s):
        return s
    close = difflib.get_close_matches(s, block_ids(), n=1, cutoff=0.88)
    return close[0] if close else None


def clean_ids(raw_ids: list, limit: int) -> list[str]:
    """Repair, drop invalid, de-duplicate, keep order, cap at `limit`."""
    out: list[str] = []
    for raw in raw_ids or []:
        fixed = repair_id(raw)
        if fixed and fixed not in out:
            out.append(fixed)
        if len(out) >= limit:
            break
    return out


# ---------- reference pictures ----------

def _first_frame(img: Image.Image) -> Image.Image:
    """Animated textures are vertical strips; keep the top square frame."""
    w, h = img.size
    return img.crop((0, 0, w, w)) if h > w else img


def reference_image(block_id: str, mode: str) -> Image.Image | None:
    """128x128 reference picture. mode: 'render' or 'texture' (nearest-neighbor upscale)."""
    if mode == "render":
        path = render_path(block_id)
        if not path.is_file():
            return None
        img = Image.open(path).convert("RGBA")
        if img.size != (REF_SIZE, REF_SIZE):  # tall renders (doors) are 128x256: fit, don't squash
            img.thumbnail((REF_SIZE, REF_SIZE), Image.LANCZOS)
            canvas = Image.new("RGBA", (REF_SIZE, REF_SIZE), (0, 0, 0, 0))
            canvas.paste(img, ((REF_SIZE - img.width) // 2, (REF_SIZE - img.height) // 2))
            img = canvas
    elif mode == "texture":
        path = texture_path(block_id)
        if not path.is_file():
            return None
        img = _first_frame(Image.open(path).convert("RGBA"))
        img = img.resize((REF_SIZE, REF_SIZE), Image.NEAREST)
    else:
        return None
    # Flatten transparency onto neutral grey so the model sees a solid picture.
    bg = Image.new("RGBA", img.size, (128, 128, 128, 255))
    return Image.alpha_composite(bg, img).convert("RGB")


# ---------- look-alikes ----------

@lru_cache(maxsize=1)
def _avg_colors() -> dict[str, tuple[float, float, float]]:
    """Average RGB of each block's flat texture (opaque pixels only)."""
    colors: dict[str, tuple[float, float, float]] = {}
    for bid in block_ids():
        path = texture_path(bid)
        if not path.is_file():
            continue
        img = _first_frame(Image.open(path).convert("RGBA"))
        px = [p for p in img.getdata() if p[3] > 0]
        if not px:
            continue
        n = len(px)
        colors[bid] = (sum(p[0] for p in px) / n, sum(p[1] for p in px) / n, sum(p[2] for p in px) / n)
    return colors


def avg_color(block_id: str) -> tuple[float, float, float] | None:
    return _avg_colors().get(block_id)


def stem(block_id: str) -> str:
    """Name stem: drop the last _part. pale_oak_planks -> pale_oak."""
    return block_id.rsplit("_", 1)[0] if "_" in block_id else block_id


def stem_siblings(block_id: str) -> list[str]:
    s = stem(block_id)
    return [b for b in block_ids() if b != block_id and (b == s or b.startswith(s + "_"))]


@lru_cache(maxsize=1)
def _texture_hashes() -> dict[str, str]:
    """Content hash of each flat texture; shape variants (stone_slab, stone_button) share stone's."""
    out = {}
    for bid in block_ids():
        path = texture_path(bid)
        if path.is_file():
            out[bid] = hashlib.md5(_first_frame(Image.open(path).convert("RGBA")).tobytes()).hexdigest()
    return out


def nearest_by_color(block_id: str, k: int) -> list[str]:
    """Nearest blocks by average texture colour, one per distinct texture."""
    c = avg_color(block_id)
    if c is None:
        return []
    hashes = _texture_hashes()
    seen = {hashes.get(block_id)}
    dists = sorted((math.dist(c, oc), b) for b, oc in _avg_colors().items() if b != block_id)
    out = []
    for _, b in dists:
        h = hashes.get(b)
        if h in seen:
            continue
        seen.add(h)
        out.append(b)
        if len(out) >= k:
            break
    return out


def select_references(candidates: list[str], cap: int | None = None) -> list[str]:
    """Candidates first, then stem siblings and colour neighbours, round-robin, capped."""
    cap = cap or settings.max_references
    chosen: list[str] = []

    def add(b: str) -> None:
        if b not in chosen and len(chosen) < cap and is_valid(b):
            chosen.append(b)

    for c in candidates:
        add(c)
    pools = []
    for c in candidates:
        pools.append(stem_siblings(c)[:cap])
        pools.append(nearest_by_color(c, cap))
    i = 0
    while len(chosen) < cap and any(i < len(p) for p in pools):
        for p in pools:
            if i < len(p):
                add(p[i])
        i += 1
    return chosen
