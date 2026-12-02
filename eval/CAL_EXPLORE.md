# Calibration with Claude Fable: exploratory (not a held-out result)

**Exploratory.** Both the 27 development boxes and the 31 held-out boxes had been used before this run (the held-out boxes in PR #5's held-out test), so nothing here is an unbiased estimate. F with Claude Fable, effort medium, one run, 13 options, no palette, no context, no shape filter (the PR #5 configuration as a single run), with one calibration click per screenshot, against the existing uncalibrated single runs of the same configuration (`eval/results_real.json`, `eval/results_heldout.json`, sample 0). One run each; part of any difference is run-to-run variation (Fable's three uncalibrated runs on the development boxes scored 19, 18 and 17 of 27).

Calibration: one labelled box per screenshot, cobblestone, then andesite, then stone_bricks, a cube preferred; left out of scoring for both columns. Auto-exposure gain then per-channel factors (`app/light.py calibration`).

| Screenshot | Set | Calibration box | Gain | Factors R, G, B |
|---|---|---|---|---|
| D9_13_28 | development | #5 `cobblestone` | 1.11 | 0.83, 0.81, 0.76 |
| D9_13_36 | development | #2 `cobblestone_stairs` (no cobblestone, andesite or stone_bricks cube; the cobblestone stairs box) | 1.40 | 1.12, 1.16, 0.90 |
| D9_13_43 | development | #7 `cobblestone` | 1.11 | 0.84, 0.82, 0.76 |
| H9_13_51 | held-out | #4 `andesite` | 1.11 | 0.92, 0.91, 0.83 |
| H9_13_59 | held-out | #4 `andesite` | 1.11 | 1.10, 1.13, 0.91 |
| D9_14_07 | development | #1 `barrel` (none of the three materials; plainest full-cube texture: barrel, pixel spread 25.7. Grindstone's texture is plainer, 21.6, but it is not a full block, so its box includes background) | 1.39 | 0.87, 1.20, 1.28 |
| H9_14_13 | held-out | #8 `cobblestone` | 1.17 | 0.67, 0.86, 0.79 |

| Boxes | Material, no cal → cal | Shape, no cal → cal | Exact, no cal → cal | Fixed | Broken |
|---|---|---|---|---|---|
| development (23) | 15 → 14 (65.2% → 60.9%) | 17 → 15 (73.9% → 65.2%) | **15 → 12 (65.2% → 52.2%)** | 2 | 5 |
| held-out (28) | 15 → 17 (53.6% → 60.7%) | 20 → 23 (71.4% → 82.1%) | **14 → 16 (50.0% → 57.1%)** | 3 | 1 |
| all (51) | 30 → 31 (58.8% → 60.8%) | 37 → 38 (72.5% → 74.5%) | **29 → 28 (56.9% → 54.9%)** | 5 | 6 |

Errors: 0. Cost: $0.0376 per box calibrated.

## Per box (exact block changed, or material changed)

| Box | True block | No calibration | Calibration | Exact |
|---|---|---|---|---|
| D9_13_28 #1 | polished_tuff_stairs | clay | polished_tuff | still wrong |
| D9_13_28 #4 | pale_oak_trapdoor | pale_oak_trapdoor | iron_trapdoor | broken |
| D9_13_28 #7 | andesite_stairs | smooth_quartz_stairs | andesite_stairs | fixed |
| D9_13_28 #9 | pale_oak_slab | quartz_stairs | quartz_slab | still wrong |
| D9_13_28 #10 | polished_tuff_stairs | andesite_stairs | mossy_cobblestone_stairs | still wrong |
| D9_13_28 #11 | pale_oak_fence_gate | pale_oak_fence_gate | iron_trapdoor | broken |
| D9_13_36 #3 | pale_oak_door | pale_oak_door | cherry_door | broken |
| D9_13_43 #1 | stripped_acacia_log | stripped_acacia_log | stripped_acacia_wood | broken |
| D9_13_43 #3 | polished_tuff_slab | gray_concrete_slab | gray_concrete | still wrong |
| D9_13_43 #5 | pale_oak_trapdoor | iron_trapdoor | pale_oak_trapdoor | fixed |
| D9_13_43 #6 | stone_bricks | stone_bricks | stone_brick_stairs | broken |
| D9_14_07 #6 | stripped_oak_log | brown_wool | stripped_birch_log | still wrong |
| H9_13_51 #3 | pale_oak_shelf | pale_oak_trapdoor | pale_oak_planks | still wrong |
| H9_13_51 #5 | polished_tuff_stairs | polished_tuff_stairs | tuff_brick_stairs | broken |
| H9_13_59 #6 | pale_oak_slab | quartz_bricks | polished_calcite_brick_slab | still wrong |
| H9_13_59 #7 | white_stained_glass_pane | pink_stained_glass_pane | glass_pane | still wrong |
| H9_13_59 #8 | polished_tuff_stairs | light_blue_terracotta | polished_tuff_stairs | fixed |
| H9_13_59 #10 | stone_bricks | packed_ice_bricks | tuff_bricks | still wrong |
| H9_14_13 #7 | andesite | purpur_block | andesite | fixed |
| H9_14_13 #9 | spruce_trapdoor | barrel | spruce_trapdoor | fixed |
| H9_14_13 #11 | stripped_oak_log | brown_mushroom_block | sulfur_stairs | still wrong |
| H9_14_13 #12 | stripped_spruce_log | brown_candle | dark_oak_log | still wrong |

Boxes with the same answer either way are not listed. Generated from `eval/results_cal_explore.json`.
