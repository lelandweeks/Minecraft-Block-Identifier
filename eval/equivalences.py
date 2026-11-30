"""Look-identical blocks, counted as correct in the lenient score.

Hand-written and deliberately short. Only blocks that look the same in game belong here.
"""
from app import assets

# X with this prefix looks exactly like X.
IDENTICAL_PREFIXES = (
    "infested_",  # infested_stone looks like stone
    "waxed_",     # waxed_copper_block looks like copper_block
)

# Explicit pairs: left looks exactly like right.
IDENTICAL_PAIRS = {
    "petrified_oak_slab": "oak_slab",
}


def canonical(block_id: str) -> str:
    if block_id in IDENTICAL_PAIRS:
        return IDENTICAL_PAIRS[block_id]
    for prefix in IDENTICAL_PREFIXES:
        if block_id.startswith(prefix) and assets.is_valid(block_id[len(prefix):]):
            return block_id[len(prefix):]
    return block_id


def same_look(a: str, b: str) -> bool:
    return canonical(a) == canonical(b)
