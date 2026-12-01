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
| **H. lookup material + Haiku shape, no material call (proposed after fixture 02 results were seen)** | 81.8% | 84.4% | 85.4% | 88.0% | 90.1% | 90.6% | $0.0532 |
| **H2. as H, Haiku decides between the lookup's top 5 when the top two are close** | 82.8% | 85.4% | 85.9% | 88.5% | 90.1% | 90.6% | $0.0557 |

## F, G, H and H2: material and shape, per fixture

| Condition | Set | Exact block | Material | Material top-3 | Shape (cube = pillar) | Material in options | Lookup top-10 material recall | Errors |
|---|---|---|---|---|---|---|---|---|
| F | 01 | 60.4% | 69.8% | 88.5% | 81.2% | 91.7% | 86.5% | 0 |
| F | 02 | 63.5% | 63.5% | 91.7% | 93.8% | 97.9% | 96.9% | 0 |
| G | 01 | 71.9% | 81.2% | 90.6% | 86.5% | 91.7% | 86.5% | 0 |
| G | 02 | 84.4% | 85.4% | 97.9% | 94.8% | 99.0% | 96.9% | 0 |
| H | 01 | 72.9% | 78.1% | 83.3% | 81.2% | 85.4% | 86.5% | 0 |
| H | 02 | 90.6% | 90.6% | 94.8% | 93.8% | 94.8% | 96.9% | 0 |
| H2 | 01 | 75.0% | 80.2% | 84.4% | 81.2% | 85.4% | 86.5% | 0 |
| H2 | 02 | 90.6% | 90.6% | 94.8% | 93.8% | 94.8% | 96.9% | 0 |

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

### 20 most common confusions, H

| True block | Predicted | Count |
|---|---|---|
| `dropper` | `deepslate_brick_wall` | 1 |
| `dispenser` | `piston` | 1 |
| `trapped_chest` | `chest` | 1 |
| `oak_slab` | `rail` | 1 |
| `petrified_oak_slab` | `crafter` | 1 |
| `infested_stone` | `stone` | 1 |
| `infested_cobblestone` | `cobblestone` | 1 |
| `infested_stone_bricks` | `cauldron` | 1 |
| `infested_cracked_stone_bricks` | `cracked_stone_bricks` | 1 |
| `infested_mossy_stone_bricks` | `mossy_stone_bricks` | 1 |
| `infested_deepslate` | `deepslate` | 1 |
| `spruce_planks` | `barrel` | 1 |
| `birch_log` | `redstone_wire` | 1 |
| `stone_stairs` | `deepslate_copper_ore` | 1 |
| `cobblestone_stairs` | `piston` | 1 |
| `brick_stairs` | `bricks` | 1 |
| `sandstone_stairs` | `birch_slab` | 1 |
| `oak_stairs` | `oak_planks` | 1 |
| `dark_oak_stairs` | `cartography_table` | 1 |
| `deepslate_tile_stairs` | `reinforced_deepslate` | 1 |

### 20 most common confusions, H2

| True block | Predicted | Count |
|---|---|---|
| `dropper` | `deepslate_brick_wall` | 1 |
| `dispenser` | `piston` | 1 |
| `trapped_chest` | `chest` | 1 |
| `oak_slab` | `rail` | 1 |
| `petrified_oak_slab` | `crafter` | 1 |
| `infested_stone` | `stone` | 1 |
| `infested_cobblestone` | `cobblestone` | 1 |
| `infested_stone_bricks` | `cauldron` | 1 |
| `infested_cracked_stone_bricks` | `cracked_stone_bricks` | 1 |
| `infested_mossy_stone_bricks` | `mossy_stone_bricks` | 1 |
| `infested_deepslate` | `deepslate` | 1 |
| `stone_stairs` | `deepslate_copper_ore` | 1 |
| `cobblestone_stairs` | `piston` | 1 |
| `brick_stairs` | `bricks` | 1 |
| `sandstone_stairs` | `birch_slab` | 1 |
| `oak_stairs` | `oak_planks` | 1 |
| `dark_oak_stairs` | `cartography_table` | 1 |
| `deepslate_tile_stairs` | `reinforced_deepslate` | 1 |
| `blackstone_stairs` | `blackstone` | 1 |
| `polished_blackstone_brick_stairs` | `polished_blackstone_bricks` | 1 |

## App default (rule: best exact block averaged over the two walls; within 2 cells, the cheaper wins)

| Method | Plain exact (cells) | Night exact (cells) | Average (cells of 36) | Cost per box (fixture eval average) |
|---|---|---|---|---|
| G | 19 | 2 | 10.5 | $0.01004 |
| F | 18 | 2 | 10.0 | $0.00055 |
| H2 | 10 | 0 | 5.0 | $0.00029 |
| H | 9 | 0 | 4.5 | $0.00028 |

Within 2 cells of the best (10.5): F, G. **Default: F** (cheapest of those).

## Shape wall

36 cells per screenshot (`eval/shape_wall_layout.json`).

| Screenshot | Model | Material | Shape (cube = pillar) | Exact block | Material top-3 | Errors | Cost |
|---|---|---|---|---|---|---|---|
| shape_wall_plain | F (claude-haiku-5-5) | 58.3% | 77.8% | 50.0% | 69.4% | 0 | $0.0198 |
| shape_wall_plain | G (claude-sonnet-5-5) | 66.7% | 80.6% | 52.8% | 77.8% | 0 | $0.3567 |
| shape_wall_plain | H (claude-haiku-5-5) | 33.3% | 77.8% | 25.0% | 44.4% | 0 | $0.0098 |
| shape_wall_plain | H2 (claude-haiku-5-5) | 36.1% | 77.8% | 27.8% | 44.4% | 0 | $0.0105 |
| shape_wall_night | F (claude-haiku-5-5) | 11.1% | 55.6% | 5.6% | 13.9% | 0 | $0.0191 |
| shape_wall_night | G (claude-sonnet-5-5) | 8.3% | 72.2% | 5.6% | 11.1% | 0 | $0.3575 |
| shape_wall_night | H (claude-haiku-5-5) | 0.0% | 55.6% | 0.0% | 0.0% | 0 | $0.0091 |
| shape_wall_night | H2 (claude-haiku-5-5) | 2.8% | 55.6% | 0.0% | 5.6% | 0 | $0.0114 |

### shape_wall_plain, F: per shape

| Shape | Cells | Material | Shape | Exact | Shapes answered |
|---|---|---|---|---|---|
| cube | 8 | 100.0% | 100.0% | 100.0% | cube 8 |
| fence | 4 | 0.0% | 50.0% | 0.0% | pillar 2, fence 2 |
| slab | 8 | 50.0% | 100.0% | 37.5% | slab 8 |
| stairs | 8 | 87.5% | 100.0% | 87.5% | stairs 8 |
| trapdoor | 4 | 50.0% | 0.0% | 0.0% | cube 4 |
| wall | 4 | 0.0% | 50.0% | 0.0% | wall 2, pillar 1, door 1 |

### shape_wall_plain, F: per material

| Material | Cells | Material | Shape | Exact | Material top-3 |
|---|---|---|---|---|---|
| cobblestone | 4 | 75.0% | 75.0% | 75.0% | 75.0% |
| dark_oak_planks | 5 | 60.0% | 60.0% | 60.0% | 80.0% |
| oak_planks | 5 | 60.0% | 80.0% | 40.0% | 80.0% |
| pale_oak_planks | 5 | 60.0% | 60.0% | 40.0% | 60.0% |
| polished_tuff | 4 | 25.0% | 100.0% | 25.0% | 25.0% |
| spruce_planks | 5 | 80.0% | 80.0% | 60.0% | 100.0% |
| stone_bricks | 4 | 50.0% | 75.0% | 50.0% | 75.0% |
| tuff_bricks | 4 | 50.0% | 100.0% | 50.0% | 50.0% |

### shape_wall_plain, G: per shape

| Shape | Cells | Material | Shape | Exact | Shapes answered |
|---|---|---|---|---|---|
| cube | 8 | 100.0% | 100.0% | 100.0% | cube 8 |
| fence | 4 | 25.0% | 50.0% | 0.0% | fence 2, wall 1, door 1 |
| slab | 8 | 25.0% | 100.0% | 12.5% | slab 8 |
| stairs | 8 | 87.5% | 87.5% | 75.0% | stairs 7, cube 1 |
| trapdoor | 4 | 75.0% | 50.0% | 50.0% | cube 2, trapdoor 2 |
| wall | 4 | 75.0% | 50.0% | 50.0% | wall 2, slab 1, cube 1 |

### shape_wall_plain, G: per material

| Material | Cells | Material | Shape | Exact | Material top-3 |
|---|---|---|---|---|---|
| cobblestone | 4 | 100.0% | 75.0% | 75.0% | 100.0% |
| dark_oak_planks | 5 | 80.0% | 60.0% | 40.0% | 100.0% |
| oak_planks | 5 | 80.0% | 100.0% | 60.0% | 100.0% |
| pale_oak_planks | 5 | 60.0% | 60.0% | 40.0% | 60.0% |
| polished_tuff | 4 | 25.0% | 75.0% | 25.0% | 25.0% |
| spruce_planks | 5 | 40.0% | 80.0% | 40.0% | 80.0% |
| stone_bricks | 4 | 75.0% | 100.0% | 75.0% | 75.0% |
| tuff_bricks | 4 | 75.0% | 100.0% | 75.0% | 75.0% |

### shape_wall_plain, H: per shape

| Shape | Cells | Material | Shape | Exact | Shapes answered |
|---|---|---|---|---|---|
| cube | 8 | 87.5% | 100.0% | 87.5% | cube 8 |
| fence | 4 | 0.0% | 50.0% | 0.0% | pillar 2, fence 2 |
| slab | 8 | 0.0% | 100.0% | 0.0% | slab 8 |
| stairs | 8 | 25.0% | 100.0% | 25.0% | stairs 8 |
| trapdoor | 4 | 75.0% | 0.0% | 0.0% | cube 4 |
| wall | 4 | 0.0% | 50.0% | 0.0% | wall 2, pillar 1, door 1 |

### shape_wall_plain, H: per material

| Material | Cells | Material | Shape | Exact | Material top-3 |
|---|---|---|---|---|---|
| cobblestone | 4 | 25.0% | 75.0% | 25.0% | 25.0% |
| dark_oak_planks | 5 | 60.0% | 60.0% | 40.0% | 60.0% |
| oak_planks | 5 | 40.0% | 80.0% | 40.0% | 60.0% |
| pale_oak_planks | 5 | 40.0% | 60.0% | 20.0% | 60.0% |
| polished_tuff | 4 | 25.0% | 100.0% | 25.0% | 25.0% |
| spruce_planks | 5 | 20.0% | 80.0% | 0.0% | 60.0% |
| stone_bricks | 4 | 25.0% | 75.0% | 25.0% | 25.0% |
| tuff_bricks | 4 | 25.0% | 100.0% | 25.0% | 25.0% |

### shape_wall_plain, H2: per shape

| Shape | Cells | Material | Shape | Exact | Shapes answered |
|---|---|---|---|---|---|
| cube | 8 | 100.0% | 100.0% | 100.0% | cube 8 |
| fence | 4 | 0.0% | 50.0% | 0.0% | pillar 2, fence 2 |
| slab | 8 | 0.0% | 100.0% | 0.0% | slab 8 |
| stairs | 8 | 25.0% | 100.0% | 25.0% | stairs 8 |
| trapdoor | 4 | 75.0% | 0.0% | 0.0% | cube 4 |
| wall | 4 | 0.0% | 50.0% | 0.0% | wall 2, pillar 1, door 1 |

### shape_wall_plain, H2: per material

| Material | Cells | Material | Shape | Exact | Material top-3 |
|---|---|---|---|---|---|
| cobblestone | 4 | 25.0% | 75.0% | 25.0% | 25.0% |
| dark_oak_planks | 5 | 60.0% | 60.0% | 40.0% | 60.0% |
| oak_planks | 5 | 40.0% | 80.0% | 40.0% | 60.0% |
| pale_oak_planks | 5 | 40.0% | 60.0% | 20.0% | 60.0% |
| polished_tuff | 4 | 25.0% | 100.0% | 25.0% | 25.0% |
| spruce_planks | 5 | 40.0% | 80.0% | 20.0% | 60.0% |
| stone_bricks | 4 | 25.0% | 75.0% | 25.0% | 25.0% |
| tuff_bricks | 4 | 25.0% | 100.0% | 25.0% | 25.0% |

### shape_wall_night, F: per shape

| Shape | Cells | Material | Shape | Exact | Shapes answered |
|---|---|---|---|---|---|
| cube | 8 | 0.0% | 100.0% | 0.0% | cube 8 |
| fence | 4 | 25.0% | 0.0% | 0.0% | pillar 3, stairs 1 |
| slab | 8 | 12.5% | 100.0% | 12.5% | slab 8 |
| stairs | 8 | 12.5% | 50.0% | 12.5% | stairs 4, other 3, cube 1 |
| trapdoor | 4 | 25.0% | 0.0% | 0.0% | cube 3, pane 1 |
| wall | 4 | 0.0% | 0.0% | 0.0% | pillar 2, other 1, door 1 |

### shape_wall_night, F: per material

| Material | Cells | Material | Shape | Exact | Material top-3 |
|---|---|---|---|---|---|
| cobblestone | 4 | 0.0% | 50.0% | 0.0% | 0.0% |
| dark_oak_planks | 5 | 80.0% | 60.0% | 40.0% | 100.0% |
| oak_planks | 5 | 0.0% | 60.0% | 0.0% | 0.0% |
| pale_oak_planks | 5 | 0.0% | 60.0% | 0.0% | 0.0% |
| polished_tuff | 4 | 0.0% | 50.0% | 0.0% | 0.0% |
| spruce_planks | 5 | 0.0% | 60.0% | 0.0% | 0.0% |
| stone_bricks | 4 | 0.0% | 50.0% | 0.0% | 0.0% |
| tuff_bricks | 4 | 0.0% | 50.0% | 0.0% | 0.0% |

### shape_wall_night, G: per shape

| Shape | Cells | Material | Shape | Exact | Shapes answered |
|---|---|---|---|---|---|
| cube | 8 | 12.5% | 100.0% | 12.5% | cube 8 |
| fence | 4 | 25.0% | 0.0% | 0.0% | wall 3, cube 1 |
| slab | 8 | 12.5% | 100.0% | 12.5% | slab 8 |
| stairs | 8 | 0.0% | 100.0% | 0.0% | stairs 8 |
| trapdoor | 4 | 0.0% | 25.0% | 0.0% | cube 3, trapdoor 1 |
| wall | 4 | 0.0% | 25.0% | 0.0% | slab 1, wall 1, cube 1, pane 1 |

### shape_wall_night, G: per material

| Material | Cells | Material | Shape | Exact | Material top-3 |
|---|---|---|---|---|---|
| cobblestone | 4 | 0.0% | 75.0% | 0.0% | 0.0% |
| dark_oak_planks | 5 | 60.0% | 80.0% | 40.0% | 80.0% |
| oak_planks | 5 | 0.0% | 60.0% | 0.0% | 0.0% |
| pale_oak_planks | 5 | 0.0% | 60.0% | 0.0% | 0.0% |
| polished_tuff | 4 | 0.0% | 75.0% | 0.0% | 0.0% |
| spruce_planks | 5 | 0.0% | 60.0% | 0.0% | 0.0% |
| stone_bricks | 4 | 0.0% | 75.0% | 0.0% | 0.0% |
| tuff_bricks | 4 | 0.0% | 100.0% | 0.0% | 0.0% |

### shape_wall_night, H: per shape

| Shape | Cells | Material | Shape | Exact | Shapes answered |
|---|---|---|---|---|---|
| cube | 8 | 0.0% | 100.0% | 0.0% | cube 8 |
| fence | 4 | 0.0% | 0.0% | 0.0% | pillar 3, stairs 1 |
| slab | 8 | 0.0% | 100.0% | 0.0% | slab 8 |
| stairs | 8 | 0.0% | 50.0% | 0.0% | stairs 4, other 3, cube 1 |
| trapdoor | 4 | 0.0% | 0.0% | 0.0% | cube 3, pane 1 |
| wall | 4 | 0.0% | 0.0% | 0.0% | pillar 2, other 1, door 1 |

### shape_wall_night, H: per material

| Material | Cells | Material | Shape | Exact | Material top-3 |
|---|---|---|---|---|---|
| cobblestone | 4 | 0.0% | 50.0% | 0.0% | 0.0% |
| dark_oak_planks | 5 | 0.0% | 60.0% | 0.0% | 0.0% |
| oak_planks | 5 | 0.0% | 60.0% | 0.0% | 0.0% |
| pale_oak_planks | 5 | 0.0% | 60.0% | 0.0% | 0.0% |
| polished_tuff | 4 | 0.0% | 50.0% | 0.0% | 0.0% |
| spruce_planks | 5 | 0.0% | 60.0% | 0.0% | 0.0% |
| stone_bricks | 4 | 0.0% | 50.0% | 0.0% | 0.0% |
| tuff_bricks | 4 | 0.0% | 50.0% | 0.0% | 0.0% |

### shape_wall_night, H2: per shape

| Shape | Cells | Material | Shape | Exact | Shapes answered |
|---|---|---|---|---|---|
| cube | 8 | 0.0% | 100.0% | 0.0% | cube 8 |
| fence | 4 | 0.0% | 0.0% | 0.0% | pillar 3, stairs 1 |
| slab | 8 | 0.0% | 100.0% | 0.0% | slab 8 |
| stairs | 8 | 0.0% | 50.0% | 0.0% | stairs 4, other 3, cube 1 |
| trapdoor | 4 | 25.0% | 0.0% | 0.0% | cube 3, pane 1 |
| wall | 4 | 0.0% | 0.0% | 0.0% | pillar 2, other 1, door 1 |

### shape_wall_night, H2: per material

| Material | Cells | Material | Shape | Exact | Material top-3 |
|---|---|---|---|---|---|
| cobblestone | 4 | 0.0% | 50.0% | 0.0% | 0.0% |
| dark_oak_planks | 5 | 20.0% | 60.0% | 0.0% | 40.0% |
| oak_planks | 5 | 0.0% | 60.0% | 0.0% | 0.0% |
| pale_oak_planks | 5 | 0.0% | 60.0% | 0.0% | 0.0% |
| polished_tuff | 4 | 0.0% | 50.0% | 0.0% | 0.0% |
| spruce_planks | 5 | 0.0% | 60.0% | 0.0% | 0.0% |
| stone_bricks | 4 | 0.0% | 50.0% | 0.0% | 0.0% |
| tuff_bricks | 4 | 0.0% | 50.0% | 0.0% | 0.0% |
