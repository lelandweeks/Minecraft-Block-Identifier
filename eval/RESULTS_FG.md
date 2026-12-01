# Eval results: conditions A-G

192 tiles from `fixture_a3_groundtruth_01` and `_02` (96 each), one block face per tile. A-E are read from `eval/results_de.json` (not rerun). F and G are from `python -m eval.run_fg`, both calls at effort `medium`. F/G top-3 = the material top 3, each composed with the shape answer. "LI" counts look-identical blocks as correct. Candidate recall: A-E = true block among the options; F/G = true material among the options. The texture lookups (D, E, F, G) were tuned on fixture 01, so the fixture 02 column is the fair comparison.

| Condition | Top-1 strict | Top-1 LI | Top-3 strict | Top-3 LI | Candidate recall | Fixture 02 top-1 strict | Cost (192 tiles) |
|---|---|---|---|---|---|---|---|
| A. no reference pictures | 18.2% | 19.8% | 36.5% | 38.5% | 47.4% | 15.6% | $0.0375 |
| B. flat 16x16 textures | 27.1% | 29.2% | 41.1% | 43.8% | 47.4% | 25.0% | $0.0454 |
| C. 128x128 block pictures | 28.1% | 29.2% | 41.7% | 44.3% | 47.4% | 30.2% | $0.0453 |
| D. texture lookup only, no model | 32.8% | 32.8% | 55.2% | 56.2% | — | 36.5% | $0.0000 |
| E. lookup top 10 + Haiku top 3, Haiku chooses with 128x128 pictures | 49.0% | 50.5% | 71.4% | 74.0% | 81.2% | 53.1% | $0.0451 |
| **F. material + shape, Claude Haiku (both calls)** | 62.0% | 64.1% | 83.9% | 86.5% | 94.8% | 63.5% | $0.1058 |
| **G. material + shape, Claude Sonnet (both calls)** | 78.1% | 80.7% | 88.0% | 90.6% | 95.3% | 84.4% | $1.9270 |

## F and G: material and shape, per fixture

| Condition | Set | Exact block | Material | Material top-3 | Shape (cube = pillar) | Material in options | Lookup top-10 material recall | Errors |
|---|---|---|---|---|---|---|---|---|
| F | 01 | 60.4% | 69.8% | 88.5% | 81.2% | 91.7% | 86.5% | 0 |
| F | 02 | 63.5% | 63.5% | 91.7% | 93.8% | 97.9% | 96.9% | 0 |
| G | 01 | 71.9% | 81.2% | 90.6% | 86.5% | 91.7% | 86.5% | 0 |
| G | 02 | 84.4% | 85.4% | 97.9% | 94.8% | 99.0% | 96.9% | 0 |

Every fixture tile shows one face of a block; 14 of the 192 labels are stairs or slabs (see `eval/PIXEL.md`), the rest are full blocks.

Cost column: E's figure is its choosing call only (its first call was shared with A-C and cost $0.0436 for 192 tiles, `eval/results.json`); F and G include both calls and the prompt-cache writes, priced when each call was made.

## Material from the lookup instead of call 2 (same runs, no extra calls)

What the exact-block score would be if the final material were the lookup's top-1 (the lookup ran inside each pipeline run, with that run's shape answer) instead of call 2's choice. Not a tuned method; shown because the lookup and the model often disagree.

| Condition | 01 exact (call 2 material) | 01 exact (lookup material) | 02 exact (call 2 material) | 02 exact (lookup material) |
|---|---|---|---|---|
| F | 60.4% | 72.9% | 63.5% | 90.6% |
| G | 71.9% | 70.8% | 84.4% | 90.6% |

### 20 most common confusions, F

| True block | Predicted | Count |
|---|---|---|
| `deepslate` | `cobbled_deepslate` | 2 |
| `sandstone` | `sand` | 1 |
| `deepslate` | `blackstone` | 1 |
| `oxidized_copper` | `prismarine` | 1 |
| `dropper` | `stone_brick_wall` | 1 |
| `dispenser` | `cobblestone_slab` | 1 |
| `oak_slab` | `oak_stairs` | 1 |
| `petrified_oak_slab` | `polished_blackstone_stairs` | 1 |
| `smooth_stone` | `stone` | 1 |
| `stone` | `andesite` | 1 |
| `infested_stone` | `stone` | 1 |
| `infested_cobblestone` | `cobblestone` | 1 |
| `stone_bricks` | `polished_andesite` | 1 |
| `infested_stone_bricks` | `stone_brick_slab` | 1 |
| `infested_cracked_stone_bricks` | `cracked_stone_bricks` | 1 |
| `infested_mossy_stone_bricks` | `mossy_stone_bricks` | 1 |
| `infested_deepslate` | `blackstone` | 1 |
| `jungle_planks` | `mud_bricks` | 1 |
| `acacia_planks` | `bricks` | 1 |
| `dark_oak_planks` | `dirt` | 1 |

### 20 most common confusions, G

| True block | Predicted | Count |
|---|---|---|
| `deepslate` | `cobbled_deepslate` | 4 |
| `copper_block` | `waxed_copper_trapdoor` | 1 |
| `weathered_copper` | `weathered_copper_trapdoor` | 1 |
| `dropper` | `cobblestone_stairs` | 1 |
| `dispenser` | `cobblestone_stairs` | 1 |
| `trapped_chest` | `chest` | 1 |
| `oak_slab` | `oak_planks` | 1 |
| `petrified_oak_slab` | `oak_planks` | 1 |
| `stone` | `stone_slab` | 1 |
| `infested_stone` | `stone` | 1 |
| `infested_cobblestone` | `cobblestone` | 1 |
| `infested_stone_bricks` | `stone_bricks` | 1 |
| `cracked_stone_bricks` | `stone_bricks` | 1 |
| `infested_cracked_stone_bricks` | `cracked_stone_bricks` | 1 |
| `infested_mossy_stone_bricks` | `mossy_stone_bricks` | 1 |
| `infested_deepslate` | `cobbled_deepslate` | 1 |
| `stone_stairs` | `stone_slab` | 1 |
| `sandstone_stairs` | `sandstone` | 1 |
| `oak_stairs` | `oak_planks` | 1 |
| `deepslate_tile_stairs` | `deepslate_brick_stairs` | 1 |
