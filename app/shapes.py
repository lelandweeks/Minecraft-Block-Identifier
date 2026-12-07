"""Material + shape: every block ID = a material (texture family, named by its base block ID) and a shape.

    tuff_brick_stairs -> material tuff_bricks, shape stairs
    pale_oak_stairs   -> material pale_oak_planks, shape stairs

The table lives in app/data/block_shapes.json (facts, built by app/build_block_shapes.py from the MCBI
database's block_shape table plus the name rules below). compose() turns (material, shape) back into
a block ID.
"""
from __future__ import annotations

import json
from functools import lru_cache

from app.config import REPO_ROOT

SHAPES = ("cube", "stairs", "slab", "wall", "fence", "fence_gate", "trapdoor", "door", "pane", "pillar", "other")
FULL = ("cube", "pillar")  # both look like a full cube on screen

TABLE_PATH = REPO_ROOT / "app" / "data" / "block_shapes.json"

# Name suffix -> what is left is a material stem. Longest first so _wall_sign wins over _sign/_wall.
VARIANT_SUFFIXES = (
    "_wall_sign", "_sign", "_pressure_plate", "_fence_gate",
    "_trapdoor", "_door", "_stairs", "_slab", "_wall", "_fence", "_pane", "_button", "_carpet",
)
# Blocks with their own texture and a shape outside the list: their own material (oak_shelf, oak_hanging_sign).
OWN_MATERIAL_SUFFIXES = ("_hanging_sign", "_shelf")
# Stem -> base block, tried in this order. Wood names resolve to planks first (oak -> oak_planks, also
# bamboo -> bamboo_planks rather than the bamboo plant), then the stem itself, then the plural
# (tuff_brick -> tuff_bricks, deepslate_tile -> deepslate_tiles), then *_block (quartz -> quartz_block).
STEM_FORMS = ("{}_planks", "{}", "{}s", "{}_block")
# Stems no rule above can reach.
SPECIAL_STEMS = {
    "petrified_oak": "oak_planks",          # petrified_oak_slab: same texture as oak_slab
    "light_weighted": "gold_block",         # light_weighted_pressure_plate
    "heavy_weighted": "iron_block",         # heavy_weighted_pressure_plate
}
CARPET_STEMS = {"moss": "moss_block", "pale_moss": "pale_moss_block"}  # other carpets -> <color>_wool


def derive_material(block_id: str, ids: set[str] | frozenset[str]) -> str | None:
    """Base block ID whose texture family `block_id` belongs to. A block that is not a shape variant
    of another is its own material. Returns None for a variant whose base cannot be found."""
    if block_id.endswith(OWN_MATERIAL_SUFFIXES):
        return block_id
    for suf in VARIANT_SUFFIXES:
        if not block_id.endswith(suf):
            continue
        stem = block_id[: -len(suf)]
        if not stem:
            continue
        if suf == "_carpet":
            base = CARPET_STEMS.get(stem, f"{stem}_wool")
            return base if base in ids else None
        if suf == "_pane" and stem in ids:          # glass_pane -> glass
            return stem
        if stem in SPECIAL_STEMS:
            return SPECIAL_STEMS[stem] if SPECIAL_STEMS[stem] in ids else None
        for form in STEM_FORMS:
            cand = form.format(stem)
            if cand in ids and cand != block_id:
                return cand
        return None
    if block_id.endswith("_bars"):                  # iron_bars -> iron_block, waxed_copper_bars -> waxed_copper_block
        stem = block_id[: -len("_bars")]
        for form in ("{}_block", "{}"):
            if form.format(stem) in ids:
                return form.format(stem)
        return None
    return block_id


# ---------- runtime table ----------

@lru_cache(maxsize=1)
def table() -> dict[str, dict]:
    """block_id -> {"shape": ..., "material": ... or None}."""
    return json.loads(TABLE_PATH.read_text())["blocks"]


def shape_of(block_id: str) -> str | None:
    e = table().get(block_id)
    return e["shape"] if e else None


def material_of(block_id: str) -> str | None:
    e = table().get(block_id)
    return e["material"] if e else None


@lru_cache(maxsize=1)
def members() -> dict[str, list[str]]:
    """material -> every block ID made of it (the material itself first)."""
    out: dict[str, list[str]] = {}
    for bid, e in sorted(table().items()):
        if e["material"]:
            out.setdefault(e["material"], []).append(bid)
    for m, bs in out.items():
        if m in bs:
            bs.remove(m)
            bs.insert(0, m)
    return out


def materials() -> list[str]:
    return sorted(members())


# Shapes for which the lookup drops candidates that cannot take the shape (item 1 of PR #5): a box of one of these
# is never a bed, banner, redstone wire or chain.
BUILDING_SHAPES = ("cube", "stairs", "slab", "wall", "fence", "pillar")


@lru_cache(maxsize=1)
def other_only() -> frozenset[str]:
    """Materials whose blocks all have shape "other" (beds, banners, redstone wire, chains, plants, signs, ...)."""
    return frozenset(m for m, bs in members().items() if all(shape_of(b) == "other" for b in (bs or [m])))


def compose(material: str, shape: str) -> dict:
    """(material, shape) -> {"block_id", "exact": bool, "reason"}.

    exact=False means the combination does not exist (or is ambiguous); block_id is then the material's
    base block and reason says why."""
    blocks = members().get(material)
    if not blocks:
        return {"block_id": material, "exact": False, "reason": f"unknown material {material}"}
    own = shape_of(material)
    if shape in FULL and own in FULL:
        return {"block_id": material, "exact": True, "reason": ""}
    if shape == own:
        return {"block_id": material, "exact": True, "reason": ""}
    hits = [b for b in blocks if b != material and shape_of(b) == shape]
    if shape in FULL:
        hits = [b for b in blocks if b != material and shape_of(b) in FULL]
    if len(hits) == 1:
        return {"block_id": hits[0], "exact": True, "reason": ""}
    if not hits:
        return {"block_id": material, "exact": False, "reason": f"no {shape} exists for {material}"}
    return {"block_id": material, "exact": False,
            "reason": f"several {shape}-shaped blocks exist for {material}: {', '.join(sorted(hits))}"}
