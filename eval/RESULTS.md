# Eval results

Model `claude-haiku-5-5`, 192 tiles from `fixture_a3_groundtruth_01.json` and `fixture_a3_groundtruth_02.json`, unsure threshold 0.6. Run finished 2026-11-30 13:59:14.
Step 2 only, with candidates from a step-1-style call on each tile. "Look-identical" counts `infested_X`=`X`, `waxed_X`=`X`, `petrified_oak_slab`=`oak_slab` as correct.

| Condition | Top-1 strict | Top-1 look-identical | Top-3 strict | Top-3 look-identical | Wrong answers flagged unsure (strict / LI) | Flags on right answers (strict / LI) | Tokens in / out / cache read | Cost |
|---|---|---|---|---|---|---|---|---|
| A. no reference pictures | 18.2% | 19.8% | 36.5% | 38.5% | 78.3% / 79.2% | 12.1% / 12.9% | 179,972 / 39,030 / 0 | $0.0375 |
| B. flat 16x16 textures (nearest-neighbour to 128) | 27.1% | 29.2% | 41.1% | 43.8% | 82.1% / 83.8% | 18.4% / 19.1% | 253,502 / 40,056 / 0 | $0.0454 |
| C. 128x128 block pictures | 28.1% | 29.2% | 41.7% | 44.3% | 79.7% / 80.1% | 24.1% / 24.8% | 253,694 / 39,815 / 0 | $0.0453 |

Shared step-1 tile calls: 48,576 input, 33,541 output, 2,199,360 cache-read, 0 cache-write tokens, $0.0436. Errors per condition: A=0, B=0, C=0.

**Best strict top-1: condition C (C. 128x128 block pictures).** The web app uses this condition by default.

## 20 most common confusions, condition A

| True block | Predicted top-1 | Count | Look-identical |
|---|---|---|---|
| `deepslate` | `cobbled_deepslate` | 4 |  |
| `granite` | `brown_terracotta` | 3 |  |
| `stone` | `andesite` | 2 |  |
| `andesite` | `tuff` | 2 |  |
| `diorite` | `andesite` | 2 |  |
| `copper_block` | `red_terracotta` | 2 |  |
| `oxidized_copper` | `prismarine` | 2 |  |
| `smooth_stone` | `stone` | 2 |  |
| `redstone_block` | `netherrack` | 2 |  |
| `gravel` | `tuff` | 1 |  |
| `exposed_copper` | `mossy_cobblestone` | 1 |  |
| `weathered_copper` | `pale_moss_block` | 1 |  |
| `dropper` | `stone_brick_slab` | 1 |  |
| `dispenser` | `cobblestone_slab` | 1 |  |
| `observer` | `infested_stone` | 1 |  |
| `trapped_chest` | `barrel` | 1 |  |
| `oak_slab` | `dirt_path` | 1 |  |
| `petrified_oak_slab` | `sandstone_slab` | 1 |  |
| `infested_stone` | `stone` | 1 | yes |
| `cobblestone` | `gravel` | 1 |  |

## 20 most common confusions, condition B

| True block | Predicted top-1 | Count | Look-identical |
|---|---|---|---|
| `deepslate` | `cobbled_deepslate` | 2 |  |
| `copper_block` | `terracotta` | 2 |  |
| `exposed_copper` | `terracotta` | 2 |  |
| `weathered_copper` | `pale_moss_block` | 2 |  |
| `crimson_planks` | `nether_bricks` | 2 |  |
| `red_terracotta` | `terracotta` | 2 |  |
| `dirt` | `grass_block` | 1 |  |
| `gravel` | `cobblestone` | 1 |  |
| `granite` | `rooted_dirt` | 1 |  |
| `diorite` | `gravel` | 1 |  |
| `oxidized_copper` | `prismarine` | 1 |  |
| `dropper` | `cobblestone_slab` | 1 |  |
| `dispenser` | `cobblestone_slab` | 1 |  |
| `observer` | `infested_stone` | 1 |  |
| `trapped_chest` | `barrel` | 1 |  |
| `oak_slab` | `cut_sandstone` | 1 |  |
| `petrified_oak_slab` | `oak_planks` | 1 |  |
| `stone` | `andesite` | 1 |  |
| `infested_stone` | `stone` | 1 | yes |
| `infested_cobblestone` | `cobblestone` | 1 | yes |

## 20 most common confusions, condition C

| True block | Predicted top-1 | Count | Look-identical |
|---|---|---|---|
| `deepslate` | `cobbled_deepslate` | 4 |  |
| `oak_planks` | `birch_planks` | 3 |  |
| `copper_block` | `terracotta` | 2 |  |
| `oxidized_copper` | `prismarine` | 2 |  |
| `stone` | `andesite` | 2 |  |
| `crimson_planks` | `nether_bricks` | 2 |  |
| `redstone_block` | `nether_wart_block` | 2 |  |
| `sandstone` | `sand` | 1 |  |
| `gravel` | `cobblestone` | 1 |  |
| `granite` | `rooted_dirt` | 1 |  |
| `diorite` | `gravel` | 1 |  |
| `exposed_copper` | `rooted_dirt` | 1 |  |
| `weathered_copper` | `moss_carpet` | 1 |  |
| `dropper` | `stone_brick_slab` | 1 |  |
| `dispenser` | `stone_brick_slab` | 1 |  |
| `observer` | `infested_stone` | 1 |  |
| `chest` | `trapped_chest` | 1 |  |
| `trapped_chest` | `barrel` | 1 |  |
| `oak_slab` | `stone` | 1 |  |
| `petrified_oak_slab` | `birch_planks` | 1 |  |
