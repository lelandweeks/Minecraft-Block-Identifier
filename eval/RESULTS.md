# Eval results

Model `claude-haiku-5-5`. 192 tiles from `fixture_a3_groundtruth_01` and `fixture_a3_groundtruth_02` (96 each), one block face per tile.
A, B and C are the first run (2026-11-30 13:59:14), read from `eval/results.json`, not rerun. D and E are from `python -m eval.run_de`, finished 2026-11-30 14:31:49.
"LI" = look-identical blocks count as correct (`infested_X`=`X`, `waxed_X`=`X`, `petrified_oak_slab`=`oak_slab`).
Candidate recall = share of tiles whose true block was among the options the model chose from (A–C: step-1 candidates + look-alikes; E: lookup top 10 + Haiku top 3, max 12). D has no model step.
Unsure flag here is the v1 rule for every model condition: top confidence < 0.6 or the step-1 top guess differs from the final top guess. The tuned flag that uses lookup distance is reported separately below.
**The texture lookup used by D and E was tuned on fixture 01** (see `eval/LOOKUP.md`), so the fixture 02 columns are the fair comparison.

## All five conditions, 192 tiles

| Condition | Top-1 strict | Top-1 LI | Top-3 strict | Top-3 LI | Candidate recall (strict / LI) | Wrong answers flagged unsure (strict / LI) | Flags on right answers (strict / LI) | Tokens in / out | Cost |
|---|---|---|---|---|---|---|---|---|---|
| A. no reference pictures | 18.2% | 19.8% | 36.5% | 38.5% | 47.4% / 50.5% | 78.3% / 79.2% | 12.1% / 12.9% | 179,972 / 39,030 | $0.0375 |
| B. flat 16x16 textures | 27.1% | 29.2% | 41.1% | 43.8% | 47.4% / 50.5% | 82.1% / 83.8% | 18.4% / 19.1% | 253,502 / 40,056 | $0.0454 |
| C. 128x128 block pictures | 28.1% | 29.2% | 41.7% | 44.3% | 47.4% / 50.5% | 79.7% / 80.1% | 24.1% / 24.8% | 253,694 / 39,815 | $0.0453 |
| D. texture lookup only, no model | 32.8% | 32.8% | 55.2% | 56.2% | — | — / — | — / — | 0 / 0 | $0.0000 |
| E. lookup top 10 + Haiku top 3, Haiku chooses with 128x128 pictures | 49.0% | 50.5% | 71.4% | 74.0% | 81.2% / 84.4% | 75.5% / 76.8% | 46.4% / 47.1% | 252,258 / 39,691 | $0.0451 |

D's flag columns are blank because it has no confidence or step-1 guess; its flag is the lookup distance threshold in the unsure-flag section.

## Per fixture

| Condition | 01 top-1 strict | 01 top-1 LI | 01 top-3 strict | 02 top-1 strict | 02 top-1 LI | 02 top-3 strict | 02 candidate recall (strict) |
|---|---|---|---|---|---|---|---|
| A. no reference pictures | 20.8% | 24.0% | 37.5% | 15.6% | 15.6% | 35.4% | 46.9% |
| B. flat 16x16 textures | 29.2% | 33.3% | 40.6% | 25.0% | 25.0% | 41.7% | 46.9% |
| C. 128x128 block pictures | 26.0% | 28.1% | 41.7% | 30.2% | 30.2% | 41.7% | 46.9% |
| D. texture lookup only, no model | 29.2% | 29.2% | 51.0% | 36.5% | 36.5% | 59.4% | — |
| E. lookup top 10 + Haiku top 3, Haiku chooses with 128x128 pictures | 44.8% | 47.9% | 68.8% | 53.1% | 53.1% | 74.0% | 86.5% |

## Where E's true block came from (strict, 192 tiles)

| Source | Tiles |
|---|---|
| lookup only | 85 (44.3%) |
| both | 62 (32.3%) |
| neither | 34 (17.7%) |
| Haiku only | 9 (4.7%) |
| lookup only (cut by cap) | 2 (1.0%) |

## Unsure flag (tuned on fixture 01, reported on fixture 02)

E's flag: unsure when the top confidence is below **T_conf = 0.55**, or the best texture-lookup distance is above **T_dist = 267.35**, or the lookup's top match and the model's top match have different flat textures. D's flag: unsure when the best lookup distance is above **104.06**. Distances are in the units of the chosen lookup function (`hist`, see `eval/LOOKUP.md`).
Thresholds chosen on fixture 01 by balanced accuracy at flagging wrong answers (strict), fixture 01; ties -> fewer flags. Fixture 01 values for the tuned E rule: 90.6% of wrong answers flagged, 36.0% of flags on right answers.

Fixture 02 only (96 tiles, strict):

| Flag rule | Wrong answers flagged unsure | Flags on right answers | Right answers flagged | Tiles flagged | Balanced accuracy |
|---|---|---|---|---|---|
| E, tuned rule (all three signals) | 100.0% (45 wrong) | 43.0% | 66.7% | 79/96 | 66.7% |
| E, v1 rule (confidence < 0.6 or step-1 top differs) | 80.0% (45 wrong) | 50.0% | 70.6% | 72/96 | 54.7% |
| E, confidence < 0.55 only | 46.7% (45 wrong) | 27.6% | 15.7% | 29/96 | 65.5% |
| E, lookup distance > 267.35 only | 4.4% (45 wrong) | 71.4% | 9.8% | 7/96 | 47.3% |
| E, lookup top and model top have different textures only | 97.8% (45 wrong) | 40.5% | 58.8% | 74/96 | 69.5% |
| D, lookup distance > 104.06 | 73.8% (61 wrong) | 40.0% | 85.7% | 75/96 | 44.0% |

## 20 most common confusions, condition E

| True block | Predicted top-1 | Count | Look-identical | Same flat texture |
|---|---|---|---|---|
| `deepslate` | `cobbled_deepslate` | 4 |  |  |
| `stone` | `andesite` | 3 |  |  |
| `dirt` | `coarse_dirt` | 2 |  |  |
| `redstone_block` | `nether_wart_block` | 2 |  |  |
| `stone` | `cobblestone` | 1 |  |  |
| `cobblestone` | `stone` | 1 |  |  |
| `sandstone` | `sand` | 1 |  |  |
| `andesite` | `tuff` | 1 |  |  |
| `oxidized_copper` | `prismarine` | 1 |  |  |
| `dropper` | `cobblestone` | 1 |  |  |
| `dispenser` | `cobblestone` | 1 |  |  |
| `observer` | `infested_stone` | 1 |  |  |
| `trapped_chest` | `barrel` | 1 |  |  |
| `oak_slab` | `sand` | 1 |  |  |
| `petrified_oak_slab` | `oak_planks` | 1 |  | yes |
| `smooth_stone` | `stone` | 1 |  |  |
| `infested_stone` | `andesite` | 1 |  |  |
| `infested_cobblestone` | `cobblestone` | 1 | yes | yes |
| `infested_stone_bricks` | `stone_bricks` | 1 | yes | yes |
| `cracked_stone_bricks` | `stone_bricks` | 1 |  |  |

## 20 most common confusions, condition D

| True block | Predicted top-1 | Count | Look-identical | Same flat texture |
|---|---|---|---|---|
| `deepslate` | `hopper` | 4 |  |  |
| `dirt` | `mud_bricks` | 2 |  |  |
| `granite` | `ancient_debris` | 2 |  |  |
| `stone` | `iron_ore` | 1 |  |  |
| `oak_planks` | `spruce_trapdoor` | 1 |  |  |
| `cobblestone` | `chiseled_stone_bricks` | 1 |  |  |
| `bricks` | `ancient_debris` | 1 |  |  |
| `andesite` | `iron_door` | 1 |  |  |
| `copper_block` | `copper_door` | 1 |  |  |
| `exposed_copper` | `light_gray_terracotta` | 1 |  |  |
| `dropper` | `deepslate_bricks` | 1 |  |  |
| `dispenser` | `deepslate_bricks` | 1 |  |  |
| `observer` | `dropper` | 1 |  |  |
| `trapped_chest` | `dead_bush` | 1 |  |  |
| `oak_slab` | `rail` | 1 |  |  |
| `petrified_oak_slab` | `smoker` | 1 |  |  |
| `smooth_stone` | `stonecutter` | 1 |  |  |
| `infested_stone` | `iron_ore` | 1 |  |  |
| `cobblestone` | `polished_calcite_slab` | 1 |  |  |
| `infested_cobblestone` | `stone_bricks` | 1 |  |  |

The A, B and C confusion tables from the first run are in `eval/results.json` (`conditions.<X>.top_confusions`).
