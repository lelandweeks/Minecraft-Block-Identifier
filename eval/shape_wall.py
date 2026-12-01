"""Generate the shape test wall: eval/out/shape_wall.litematic (git-ignored) + eval/shape_wall_layout.json.

    python3.11 -m eval.shape_wall

Minecraft 26.1.2, data version 4790. Columns are materials, rows are shapes:

            stone section (4 columns)                 wood section (4 columns)
            polished_tuff tuff_bricks cobble stone_br  pale_oak spruce oak dark_oak
    row 0   cube ...                                   planks ...
    row 1   stairs ...                                 stairs ...
    row 2   slab ...                                   slab ...
    row 3   wall ...                                   fence ...
    row 4   (empty)                                    trapdoor ...

Geometry (schematic coordinates, +x = east, +y = up, +z = south):
- The viewer stands on the south side (+z) looking north; +x is to the viewer's right.
- Item plane z = 2. One air block between neighbours: horizontal pitch 2 (item, air), vertical pitch 3
  (item, air, black_concrete shelf block directly under the next item down).
- black_concrete backdrop at z = 0, two blocks behind the items (z = 1 is air), so fences and walls stay
  single posts.
- One magenta_concrete marker one grid step diagonally outside each corner of the 8 x 5 grid, in the
  item plane, so the 4 markers sit on the same lattice as the cells.
- Every blockstate is set explicitly. Stairs face east (step profile seen side-on from the south), slabs
  are bottom slabs, trapdoors are open, facing north = the panel stands upright on the block's south edge
  with its face toward the viewer. Walls are a lone post (up=true, no sides); fences have no sides.

The layout file gives, for each cell, its block ID, material, shape, grid column/row and the centre of its
front face in "wall units" (blocks; u to the right, v down, origin = top-left marker centre).
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from app import assets, shapes
from app.config import REPO_ROOT

MC_DATA_VERSION = 4790  # Minecraft 26.1.2
OUT_DIR = REPO_ROOT / "eval" / "out"
LITEMATIC = OUT_DIR / "shape_wall.litematic"
LAYOUT = REPO_ROOT / "eval" / "shape_wall_layout.json"
PRISM_SCHEMATICS = Path("/Users/leland/Library/Application Support/PrismLauncher/instances/26.1.2/minecraft/schematics")

STONE = ["polished_tuff", "tuff_bricks", "cobblestone", "stone_bricks"]
STONE_SHAPES = ["cube", "stairs", "slab", "wall"]
WOOD = ["pale_oak", "spruce", "oak", "dark_oak"]
WOOD_SHAPES = ["cube", "stairs", "slab", "fence", "trapdoor"]
N_COLS, N_ROWS = 8, 5
PITCH_X, PITCH_Y = 2, 3
Z_BACKDROP, Z_ITEMS = 0, 2
BACKDROP, MARKER = "minecraft:black_concrete", "minecraft:magenta_concrete"
MARKER_ORDER = ["top-left", "top-right", "bottom-right", "bottom-left"]


def block_id(material_prefix: str, shape: str, wood: bool) -> str:
    if wood:
        return f"{material_prefix}_planks" if shape == "cube" else f"{material_prefix}_{shape}"
    if shape == "cube":
        return material_prefix
    stem = material_prefix[:-1] if material_prefix.endswith("bricks") else material_prefix  # tuff_bricks -> tuff_brick
    return f"{stem}_{shape}"


def state_props(shape: str) -> dict[str, str]:
    """Every property of the block, set explicitly."""
    if shape == "cube":
        return {}
    if shape == "stairs":
        return {"facing": "east", "half": "bottom", "shape": "straight", "waterlogged": "false"}
    if shape == "slab":
        return {"type": "bottom", "waterlogged": "false"}
    if shape == "wall":
        return {"up": "true", "north": "none", "south": "none", "east": "none", "west": "none", "waterlogged": "false"}
    if shape == "fence":
        return {"north": "false", "south": "false", "east": "false", "west": "false", "waterlogged": "false"}
    if shape == "trapdoor":
        return {"facing": "north", "half": "bottom", "open": "true", "powered": "false", "waterlogged": "false"}
    raise ValueError(shape)


def cells() -> list[dict]:
    out = []
    for c in range(N_COLS):
        wood = c >= 4
        prefix = (WOOD if wood else STONE)[c % 4]
        for r, shape in enumerate(WOOD_SHAPES if wood else STONE_SHAPES):
            bid = block_id(prefix, shape, wood)
            assert assets.is_valid(bid), bid
            assert shapes.shape_of(bid) == shape, (bid, shapes.shape_of(bid), shape)
            out.append({"block_id": bid, "material": shapes.material_of(bid), "shape": shape,
                        "section": "wood" if wood else "stone", "col": c, "row": r,
                        "blockstate": state_props(shape)})
    return out


# Lattice position (col, row) with col in -1..N_COLS and row in -1..N_ROWS (markers sit on -1 and N).
def xy(col: int, row: int) -> tuple[int, int]:
    """Schematic x, y of the item at lattice (col, row); row 0 is the top shape row."""
    return 1 + PITCH_X * (col + 1), 1 + PITCH_Y * (N_ROWS - row)


def uv(col: int, row: int) -> tuple[float, float]:
    """Front-face centre in wall units (blocks), origin at the top-left marker, u right, v down."""
    x, y = xy(col, row)
    x0, y0 = xy(-1, -1)
    return float(x - x0), float(y0 - y)


MARKERS = {"top-left": (-1, -1), "top-right": (N_COLS, -1), "bottom-right": (N_COLS, N_ROWS),
           "bottom-left": (-1, N_ROWS)}


def build() -> tuple[object, dict]:
    from litemapy import BlockState, Region

    cs = cells()
    width = xy(N_COLS, 0)[0] + 2          # one backdrop column beyond the right markers
    height = xy(0, -1)[1] + 2
    reg = Region(0, 0, 0, width, height, Z_ITEMS + 1)
    black = BlockState(BACKDROP)
    for x in range(width):
        for y in range(height):
            reg[x, y, Z_BACKDROP] = black
    for c in cs:
        x, y = xy(c["col"], c["row"])
        reg[x, y, Z_ITEMS] = BlockState(f"minecraft:{c['block_id']}", **c["blockstate"])
        reg[x, y - 1, Z_ITEMS] = black   # shelf
    for name, (col, row) in MARKERS.items():
        x, y = xy(col, row)
        reg[x, y, Z_ITEMS] = BlockState(MARKER)
    for c in cs:
        c["u"], c["v"] = uv(c["col"], c["row"])
    layout = {
        "about": ("Ground truth for the shape test wall (eval/shape_wall.py). Viewer stands south (+z) of the "
                  "wall looking north. u/v = front-face centre in blocks from the top-left marker centre, "
                  "u to the right, v down. A cell's box is its 1 x 1 block front face: u +/- 0.5, v +/- 0.5."),
        "minecraft": "26.1.2", "mc_data_version": MC_DATA_VERSION,
        "grid": {"cols": N_COLS, "rows": N_ROWS, "pitch_u": PITCH_X, "pitch_v": PITCH_Y},
        "marker_block": "magenta_concrete", "marker_click_order": MARKER_ORDER,
        "markers": {k: dict(zip(("u", "v"), uv(*v))) for k, v in MARKERS.items()},
        "n_cells": len(cs),
        "cells": cs,
    }
    sch = reg.as_schematic(name="shape_wall", author="minecraft-block-identifier",
                           description="Shape test wall: 8 materials x stone/wood shapes, 36 cells",
                           mc_version=MC_DATA_VERSION)
    return sch, layout


def main() -> int:
    sch, layout = build()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sch.save(str(LITEMATIC))
    LAYOUT.write_text(json.dumps(layout, indent=1) + "\n")
    print(f"Wrote {LITEMATIC} and {LAYOUT.relative_to(REPO_ROOT)} ({layout['n_cells']} cells)")
    if PRISM_SCHEMATICS.is_dir():
        shutil.copy2(LITEMATIC, PRISM_SCHEMATICS / LITEMATIC.name)
        print(f"Copied to {PRISM_SCHEMATICS / LITEMATIC.name}")
    else:
        print(f"Prism schematics folder not found ({PRISM_SCHEMATICS}); not copied.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
