# Texture lookup: candidate recall

No API calls. 96 tiles in fixture 01, 96 in fixture 02. Run finished 2026-11-30 14:27:46.
Query = tile resized to 16x16 with area averaging. Ranking over all 1213 valid block textures, with identical textures collapsed to one entry (682 distinct textures; full blocks win ties, e.g. `oak_planks` over `oak_stairs`).
Recall@k = share of tiles whose true block is in the top k. Look-identical (LI) also counts `infested_X`=`X`, `waxed_X`=`X`, `petrified_oak_slab`=`oak_slab`.

## Fixture 01 (tuning set), best settings per distance function

| Distance function | Settings (tuned on 01) | @1 strict | @5 strict | @12 strict | @1 LI | @5 LI | @12 LI |
|---|---|---|---|---|---|---|---|
| (a) per-pixel Lab distance after matching mean brightness | `{"brightness": "gain", "gain_max": 1.25, "shift": 1}` | 14.6% | 34.4% | 53.1% | 14.6% | 38.5% | 57.3% |
| (b) mean Lab colour + Lab colour histogram | `{"l_weight": 2.0, "hist_weight": 320.0, "match_brightness": true, "gain_max": 2.0}` | 29.2% | 61.5% | 72.9% | 29.2% | 64.6% | 78.1% |
| (c) blend of (a) and (b) | `{"pixel_share": 0.1, "pixel_params": {"brightness": "gain", "gain_max": 1.25, "shift": 1}, "hist_params": {"l_weight": 2.0, "hist_weight": 320.0, "match_brightness": true, "gain_max": 2.0}}` | 31.2% | 62.5% | 71.9% | 31.2% | 66.7% | 77.1% |

Same settings without collapsing identical textures (shape variants such as `stone_slab` take their own slots):

| Distance function | @1 strict | @5 strict | @12 strict | @1 LI | @5 LI | @12 LI |
|---|---|---|---|---|---|---|
| (a) per-pixel Lab distance after matching mean brightness | 14.6% | 27.1% | 46.9% | 14.6% | 30.2% | 46.9% |
| (b) mean Lab colour + Lab colour histogram | 29.2% | 51.0% | 72.9% | 29.2% | 52.1% | 74.0% |
| (c) blend of (a) and (b) | 31.2% | 53.1% | 76.0% | 31.2% | 55.2% | 76.0% |

Variants inside (a) and (b), best setting of each on fixture 01 (strict). The literal versions lose badly: in-game faces are darker than the flat texture (median tile/texture brightness ratio 0.79 on fixture 01) and tiles sit up to about one texel off the texture grid.

| Variant | Settings | @1 | @5 | @12 |
|---|---|---|---|---|
| (a) brightness matched by L* shift (literal), no shift search | `{"brightness": "lshift", "shift": 0}` | 1.0% | 6.2% | 17.7% |
| (a) L* shift + one-texel shift search | `{"brightness": "lshift", "shift": 1}` | 3.1% | 12.5% | 21.9% |
| (a) sRGB gain (crop only brightened), no shift search | `{"brightness": "gain", "gain_max": 1.25, "shift": 0}` | 5.2% | 25.0% | 42.7% |
| (a) sRGB gain + one-texel shift search | `{"brightness": "gain", "gain_max": 1.25, "shift": 1}` | 14.6% | 34.4% | 53.1% |
| (b) no brightness matching (literal) | `{"l_weight": 2.0, "hist_weight": 160.0, "match_brightness": false, "gain_max": 2.0}` | 5.2% | 20.8% | 42.7% |
| (b) with the sRGB brightness gain | `{"l_weight": 2.0, "hist_weight": 320.0, "match_brightness": true, "gain_max": 2.0}` | 29.2% | 61.5% | 72.9% |

**Chosen on fixture 01: (b) mean Lab colour + Lab colour histogram** (best strict recall@12 on fixture 01, then @5, then @1).

Tuning used fixture 01 only. Disclosure: while building this, the grid was widened three times (adding the brightness gain, the one-texel shift search, larger histogram weights and lower gain caps), and each development run printed the chosen function's fixture 02 recall. No setting was picked by looking at fixture 02.

`app/lookup.py` uses method `hist` with `{"l_weight": 2.0, "hist_weight": 320.0, "match_brightness": true, "gain_max": 2.0}` (matches this run).

## Fixture 02 (held out), chosen function only

| | @1 strict | @5 strict | @12 strict | @1 LI | @5 LI | @12 LI |
|---|---|---|---|---|---|---|
| identical textures collapsed | 36.5% | 72.9% | 85.4% | 36.5% | 72.9% | 85.4% |
| not collapsed | 36.5% | 57.3% | 76.0% | 36.5% | 57.3% | 76.0% |

## Texture handling

- 1223 texture files; 1213 indexed (one per valid block ID).
- Not indexed, not a valid block ID (10): `copper_golem_statue`, `exposed_copper_golem_statue`, `lava`, `oxidized_copper_golem_statue`, `water`, `waxed_copper_golem_statue`, `waxed_exposed_copper_golem_statue`, `waxed_oxidized_copper_golem_statue`, `waxed_weathered_copper_golem_statue`, `weathered_copper_golem_statue`.
- Valid IDs with no texture file: 0. Fully transparent textures: 0.
- Animation strips, first 16x16 frame used (30): `chain_command_block (36 frames)`, `command_block (36 frames)`, `copper_lantern (3 frames)`, `crimson_hyphae (45 frames)`, `crimson_stem (45 frames)`, `exposed_copper_lantern (3 frames)`, `fire (32 frames)`, `kelp (20 frames)`, `lantern (3 frames)`, `magma_block (27 frames)`, `oxidized_copper_lantern (3 frames)`, `prismarine (198 frames)`, `prismarine_slab (198 frames)`, `prismarine_stairs (198 frames)`, `prismarine_wall (198 frames)`, `repeating_command_block (36 frames)`, `sculk (36 frames)`, `sculk_vein (36 frames)`, `sea_lantern (5 frames)`, `seagrass (18 frames)`, `soul_fire (32 frames)`, `soul_lantern (3 frames)`, `tall_seagrass (19 frames)`, `warped_hyphae (45 frames)`, `warped_stem (45 frames)`, `waxed_copper_lantern (3 frames)`, `waxed_exposed_copper_lantern (3 frames)`, `waxed_oxidized_copper_lantern (3 frames)`, `waxed_weathered_copper_lantern (3 frames)`, `weathered_copper_lantern (3 frames)`.
- Taller-than-wide but not animation strips, whole image area-averaged to 16x16 (28): `black_banner (20x40)`, `blue_banner (20x40)`, `brown_banner (20x40)`, `chest (14x15)`, `copper_chest (14x15)`, `cyan_banner (20x40)`, `decorated_pot (14x16)`, `ender_chest (14x15)`, `exposed_copper_chest (14x15)`, `gray_banner (20x40)`, `green_banner (20x40)`, `light_blue_banner (20x40)`, `light_gray_banner (20x40)`, `lime_banner (20x40)`, `magenta_banner (20x40)`, `orange_banner (20x40)`, `oxidized_copper_chest (14x15)`, `pink_banner (20x40)`, `purple_banner (20x40)`, `red_banner (20x40)`, `trapped_chest (14x15)`, `waxed_copper_chest (14x15)`, `waxed_exposed_copper_chest (14x15)`, `waxed_oxidized_copper_chest (14x15)`, `waxed_weathered_copper_chest (14x15)`, `weathered_copper_chest (14x15)`, `white_banner (20x40)`, `yellow_banner (20x40)`.
- Textures with transparent pixels (304): pixels weighted by alpha; fully transparent pixels ignored.
- Grayscale textures (51): `anvil`, `bedrock`, `black_stained_glass`, `black_stained_glass_pane`, `chipped_anvil`, `chiseled_stone_bricks`, `coal_block`, `cobblestone`, `cobblestone_slab`, `cobblestone_stairs`, `cobblestone_wall`, `cracked_stone_bricks`, `damaged_anvil`, `diorite`, `diorite_slab`, `diorite_stairs`, `diorite_wall`, `dispenser`, `dropper`, `furnace`, `gray_stained_glass`, `gray_stained_glass_pane`, `grindstone`, `heavy_weighted_pressure_plate`, `infested_chiseled_stone_bricks`, `infested_cobblestone`, `infested_cracked_stone_bricks`, `infested_stone`, `infested_stone_bricks`, `iron_block`, `iron_door`, `iron_trapdoor`, `lever`, `light_gray_stained_glass`, `light_gray_stained_glass_pane`, `redstone_wire`, `smooth_stone`, `smooth_stone_slab`, `stone`, `stone_brick_slab`, `stone_brick_stairs`, `stone_brick_wall`, `stone_bricks`, `stone_button`, `stone_pressure_plate`, `stone_slab`, `stone_stairs`, `stonecutter`, `tripwire`, `white_stained_glass`, `white_stained_glass_pane`.
- Of the blocks the game tints at render time:
  - grayscale here, so the game's tint was applied: `redstone_wire`;
  - grayscale here, left untinted: none;
  - already coloured in this folder, used as is: `acacia_leaves`, `birch_leaves`, `bush`, `dark_oak_leaves`, `fern`, `grass_block`, `jungle_leaves`, `large_fern`, `leaf_litter`, `lily_pad`, `mangrove_leaves`, `melon_stem`, `oak_leaves`, `potted_fern`, `pumpkin_stem`, `short_grass`, `spruce_leaves`, `sugar_cane`, `tall_grass`, `vine`, `water_cauldron`;
  - no texture file: `attached_melon_stem`, `attached_pumpkin_stem`.
  The other grayscale textures (stone, cobblestone, iron, glass and so on) are grey in game too.
- Identical-texture groups: 207 (full list in `eval/lookup_results.json`).
