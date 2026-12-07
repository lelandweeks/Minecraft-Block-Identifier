"""Build app/data/block_shapes.json: block ID -> {shape, material} for every valid block ID.

    python3.11 -m app.build_block_shapes

Shape source, per block:
  1. block_shape.shape_class in the MCBI database (opened READ-ONLY with apsw; MCBI_DB env var overrides
     the path). Its extra classes button / pressure_plate / carpet are folded into "other", because the
     app's shape list has no such entry.
  2. SHAPE_OVERRIDES below for rows where the database is inconsistent with itself (listed in the JSON).
  3. Name-suffix rules for block IDs the database does not have (listed in the JSON).
If the database file is missing, every block falls back to rule 3 and the JSON says so.

Material comes from app.shapes.derive_material (name rules, see that module), cross-checked against the
database's block_variants table and against identical flat textures. Writes facts only, no textures.
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path

from app import assets, lookup
from app.config import REPO_ROOT
from app.shapes import SHAPES, derive_material

DB_PATH = Path(os.environ.get("MCBI_DB", "/Users/leland/projects/mc-blk-intelli/db/minecraft_blocks.db"))
OUT = REPO_ROOT / "app" / "data" / "block_shapes.json"
FOLD = {"button": "other", "pressure_plate": "other", "carpet": "other"}

# Database rows that disagree with the database's own treatment of the same kind of block.
SHAPE_OVERRIDES = {
    "poplar_sign": ("other", "every other *_sign is 'other' in the database"),
    "poplar_hanging_sign": ("other", "every other *_hanging_sign is 'other' in the database"),
}
for _b in ("lantern", "soul_lantern", "copper_lantern", "exposed_copper_lantern", "weathered_copper_lantern",
           "oxidized_copper_lantern", "waxed_copper_lantern", "waxed_exposed_copper_lantern",
           "waxed_weathered_copper_lantern", "waxed_oxidized_copper_lantern"):
    SHAPE_OVERRIDES[_b] = ("other", "a lantern is a small hanging model, not a full cube")
for _b in ("iron_chain", "copper_chain", "exposed_copper_chain", "weathered_copper_chain", "oxidized_copper_chain",
           "waxed_copper_chain", "waxed_exposed_copper_chain", "waxed_weathered_copper_chain",
           "waxed_oxidized_copper_chain"):
    SHAPE_OVERRIDES[_b] = ("other", "a chain is a thin model, not a full cube")

SUFFIX_SHAPES = (("_fence_gate", "fence_gate"), ("_trapdoor", "trapdoor"), ("_door", "door"),
                 ("_stairs", "stairs"), ("_slab", "slab"), ("_wall", "wall"), ("_fence", "fence"),
                 ("_pane", "pane"), ("_bars", "pane"), ("_pillar", "pillar"), ("_log", "pillar"),
                 ("_wood", "pillar"), ("_stem", "pillar"), ("_hyphae", "pillar"))
# Blocks missing from the database whose name says nothing about the shape: decided by hand.
MANUAL_NOT_IN_DB = {
    "brittle_ice": "cube", "chiseled_packed_ice": "cube", "chiseled_soulshale": "cube",
    "packed_ice_bricks": "cube", "snow_bricks": "cube", "polished_calcite": "cube",
    "polished_calcite_bricks": "cube",
    "ice_crystal": "other", "icicle": "other", "red_shrub": "other", "shelf_mushroom": "other", "straw_bed": "other",
}


def shape_from_name(bid: str) -> str | None:
    if bid in MANUAL_NOT_IN_DB:
        return MANUAL_NOT_IN_DB[bid]
    for suf, shape in SUFFIX_SHAPES:
        if bid.endswith(suf):
            return shape
    return None


def read_db() -> tuple[dict[str, str], dict[str, set[str]]] | None:
    if not DB_PATH.is_file():
        return None
    import apsw
    conn = apsw.Connection(f"file:{DB_PATH}?mode=ro", flags=apsw.SQLITE_OPEN_READONLY | apsw.SQLITE_OPEN_URI)
    cur = conn.cursor()
    shapes = {n.removeprefix("minecraft:"): s for n, s in cur.execute(
        "SELECT b.name, s.shape_class FROM block_shape s JOIN blocks b ON b.id = s.block_id")}
    bases: dict[str, set[str]] = {}
    for row in cur.execute("SELECT base_block_id, slab_id, stairs_id, wall_id, fence_id, trapdoor_id FROM block_variants"):
        for v in row[1:]:
            if v:
                bases.setdefault(v, set()).add(row[0])
    conn.close()
    return shapes, bases


def main() -> int:
    ids = list(assets.block_ids())
    idset = frozenset(ids)
    db = read_db()
    db_shapes, db_bases = db if db else ({}, {})
    out, src = {}, Counter()
    not_in_db, unresolved_shape, overridden = [], [], []
    for bid in ids:
        if bid in SHAPE_OVERRIDES and bid in db_shapes:
            shape = SHAPE_OVERRIDES[bid][0]
            overridden.append({"block_id": bid, "database": db_shapes[bid], "used": shape,
                               "why": SHAPE_OVERRIDES[bid][1]})
            src["override"] += 1
        elif bid in db_shapes:
            shape = FOLD.get(db_shapes[bid], db_shapes[bid])
            src["database"] += 1
        else:
            shape = shape_from_name(bid)
            not_in_db.append(bid)
            if shape is None:
                shape = "other"
                unresolved_shape.append(bid)
            src["name_rule"] += 1
        assert shape in SHAPES, (bid, shape)
        out[bid] = {"shape": shape, "material": derive_material(bid, idset)}

    # Cross-checks (reported, not used to change anything).
    no_material = sorted(b for b, e in out.items() if e["material"] is None)
    variant_disagree = []
    for v, bs in sorted(db_bases.items()):
        if v in out and out[v]["material"] not in bs:
            variant_disagree.append({"block_id": v, "material": out[v]["material"], "database_bases": sorted(bs)})
    idx = lookup.index()
    group = dict(zip(idx.ids, (int(g) for g in idx.group)))
    tex_same = Counter()
    tex_diff = []
    for b, e in out.items():
        m = e["material"]
        if m and m != b and b in group and m in group:
            same = group[b] == group[m]
            tex_same[(e["shape"], same)] += 1
            if not same and e["shape"] in ("stairs", "slab", "wall", "fence", "fence_gate"):
                tex_diff.append(b)

    payload = {
        "about": ("Shape and material for each of the app's valid block IDs. Material = base block ID of the "
                  "texture family. Built by app/build_block_shapes.py."),
        "shapes": list(SHAPES),
        "shape_source": (f"MCBI database block_shape table ({DB_PATH.name}, read-only)" if db
                         else "DATABASE MISSING: every shape derived from name suffixes"),
        "counts": {"blocks": len(out), "materials": len({e["material"] for e in out.values() if e["material"]}),
                   "shape_source": dict(src),
                   "shape": dict(Counter(e["shape"] for e in out.values()).most_common()),
                   "no_material": len(no_material),
                   "shape_other": sum(e["shape"] == "other" for e in out.values())},
        "no_material": no_material,
        "not_in_database_shape_from_name": not_in_db,
        "not_in_database_no_name_rule_set_other": unresolved_shape,
        "database_shape_overridden": overridden,
        "database_folded_to_other": sorted(FOLD),
        "variant_material_disagrees_with_database": variant_disagree,
        "variant_texture_differs_from_material": sorted(tex_diff),
        "blocks": out,
    }
    OUT.write_text(json.dumps(payload, indent=1) + "\n")
    print(f"Wrote {OUT.relative_to(REPO_ROOT)}: {len(out)} blocks, {payload['counts']['materials']} materials")
    print("shape source:", dict(src))
    print("shapes:", payload["counts"]["shape"])
    print(f"no material: {len(no_material)} {no_material}")
    print(f"shape 'other': {payload['counts']['shape_other']}")
    print(f"not in database ({len(not_in_db)}), no name rule -> other: {unresolved_shape}")
    print(f"overridden: {[o['block_id'] for o in overridden]}")
    print(f"material disagrees with database block_variants ({len(variant_disagree)}):", variant_disagree[:20])
    print("variant texture == material texture, by shape:",
          {f"{s} {'same' if same else 'diff'}": n for (s, same), n in sorted(tex_same.items())})
    print(f"stairs/slab/wall/fence/gate whose flat texture differs from its material ({len(tex_diff)}):", tex_diff)
    return 0


if __name__ == "__main__":
    sys.exit(main())
