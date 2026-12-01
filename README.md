# Minecraft Block Identifier

Class project demo. Upload a Minecraft screenshot, drag a box around one block, and get the block
as **material + shape** (for example `tuff_bricks` + `stairs` = `tuff_brick_stairs`), with
confidences, a picture of the block, the reasons and an unsure flag. A separate eval measures accuracy
against hand-labelled ground truth.

Default: method **F** with Claude Haiku (`claude-haiku-5-5`). Others via `APP_METHOD` (table below).

## How a block is chosen (method F, the default)

1. **You draw a box** around one block or one visible face. (A single click identifies a square of
   the click-size slider instead.) The page sends the screenshot region 3x the box size.
2. **Call 1, shape and first guesses.** The model sees a context view (3x the box, box outlined in
   red) and the box itself enlarged with nearest-neighbour. It answers with a **shape** from a fixed
   list (cube, stairs, slab, wall, fence, fence_gate, trapdoor, door, pane, pillar, other) with a
   confidence, up to **3 material guesses**, and one sentence.
3. **Texture lookup, no API call** (`app/matlookup.py`). Every material (808, from
   `data/block_shapes.json`) is indexed with **every distinct face texture** of the material and its
   shape variants (oak_planks also holds the oak door and trapdoor textures; oak_log holds its side
   and its top). Each face is scored by a blend of **colour** (mean Lab + Lab histogram, after
   brightening the box to the face's brightness) and **pattern** (normalised cross-correlation of
   brightness, trying shifts of up to 3 texels, the 4 rotations and their mirror images, ignoring a
   4-texel margin where neighbouring blocks leak in). A material's distance is its best face, and the
   face is reported ("matched: top face"). Identical textures count once (stone_bricks, not also
   infested_stone_bricks). If the box is clearly not one face (long side over 1.5x the short side,
   or call 1's shape is not a full cube), the lookup uses **colour only** over every pixel of the box.
4. **Call 2, material.** The model sees the box again plus the options: the lookup's top 10 and its
   own 3 guesses, de-duplicated (at most 13, under the cap of 15, so nothing is dropped). Each
   option is shown as its flat face texture (nearest-neighbour) **and** its 128x128 block picture. It
   returns the top 3 materials with confidences and one sentence.
5. **Final block = material + shape** (`app/shapes.py compose`). If that combination does not exist,
   the material's base block is returned and marked unsure: "no fence exists for tuff_bricks".
6. **Unsure flag** ([eval/UNSURE.md](eval/UNSURE.md)): the lookup and the model disagree on the
   material, the lookup's best match is far, or the combination does not exist.

Other methods:

| `APP_METHOD` | What | Cost per box (eval average) |
|---|---|---|
| `F` (default) | the steps above, Claude Haiku | $0.00055 |
| `G` | the steps above, Claude Sonnet (`claude-sonnet-5-5`) for both calls | $0.0100 |
| `H` | steps 1-3 and 5: material = the lookup's top material, no call 2 | $0.00028 |
| `H2` | as H, but when the lookup's top two materials are within 0.0297, call 2 chooses between the lookup's top 5 | $0.00029 |
| `E` | old (PR #2): lookup + Haiku picks a block ID | about $0.0005 |
| `D` | old: lookup only | $0 |

**Why F is the default.** The rule: best exact-block accuracy averaged over the plain and night
shape-wall screenshots; if two methods are within 2 cells, the cheaper one wins. G averaged 10.5 of
36 cells, F 10.0, H2 5.0, H 4.5. F is within 2 cells of G and costs about 18x less per box, so F won.
(On the ground-truth fixtures H and H2 score higher than F; see the results.)

## Assets are not in this repo

This repository is public. Mojang textures, block pictures, screenshots and eval crops are **never
committed**. They are read at runtime from local folders set in `app/config.py`, each overridable
with an environment variable:

| What | Env var |
|---|---|
| 128x128 block pictures (`<id>.png`, 1,213 files) | `BLOCK_RENDERS_DIR` |
| 16x16 flat textures, one per block (`<id>.png`) | `BLOCK_TEXTURES_DIR` |
| Every face texture (`<face name>.png`, e.g. `oak_log_top`) | `FACE_TEXTURES_DIR` |
| palette-data `blocks.json` (which faces each block has) | `BLOCKS_JSON` |
| Eval ground-truth fixtures | `GROUNDTRUTH_DIR` |

`data/block_shapes.json` (committed: facts, not assets) maps each block ID to its shape and material.
It is built by `python3.11 -m data.build_block_shapes` from the MCBI database's `block_shape` table
(opened read-only with apsw; `MCBI_DB` overrides the path) plus name rules for the 92 IDs the
database lacks. 0 block IDs have no material; 355 have shape "other".

## Run steps

```bash
python3.11 -m pip install -r requirements.txt
cp .env.example .env          # then put your real ANTHROPIC_API_KEY in .env
python3.11 -m pytest -q       # no API calls
python3.11 -m uvicorn app.main:app --port 8000
# open http://127.0.0.1:8000          identifier
# open http://127.0.0.1:8000/fixture  build a shape-wall fixture from a screenshot
```

Using the app: **drag a box** around one block (a single click uses the click-size slider). Every
identified spot stays as a marker; click it for the final block and its picture, the material top 3
(with confidences, or lookup distances for H) and the matched face, the shape with its confidence,
both reasons, and whether it is unsure and why. **Show unsure blocks** highlights unsure markers; the
**Inventory** counts final blocks. **Suggest regions (experimental)** runs the automatic region finder
over the whole screenshot.

Shape test wall: `python3.11 -m eval.shape_wall` writes `eval/out/shape_wall.litematic` (Minecraft
26.1.2) and the committed `eval/shape_wall_layout.json`. Build it, take a screenshot from the south
side, open `/fixture`, click the 4 magenta markers (top-left, top-right, bottom-right, bottom-left).
The points snap to the centre of each marker's **front face** (`app/markers.py`); check the boxes
drawn over the image and save `samples/fixture_<name>.json`.

Eval (every model response is cached in `cache/`, so reruns only pay for new calls; spend is tracked
per model in `cache/spend.json` with hard ceilings; every run prints a 10-tile smoke test and the
projected cost first):

```bash
python3.11 -m eval.pixel_diagnosis        # why per-pixel matching scored 14.6% -> eval/PIXEL.md (no API)
python3.11 -m eval.material_lookup_eval   # material lookup tuning + recall -> eval/LOOKUP_MATERIAL.md (no API)
python3.11 -m eval.run_fg F               # F on the fixtures and shape walls -> eval/RESULTS_FG.md
python3.11 -m eval.run_fg G
python3.11 -m eval.run_fg H
python3.11 -m eval.run_fg H2all --only fixture01 && python3.11 -m eval.h2_tune   # tune H2 -> eval/H2.md
python3.11 -m eval.run_fg H2
python3.11 -m eval.unsure_fg              # unsure flag tuning -> eval/UNSURE.md (no API)
```

## Measured results

192 tiles (one block face each) from the two sanctioned ground-truth fixtures, 96 per fixture.
A-E are from earlier runs and were not rerun; F, G, H and H2 are from `python -m eval.run_fg` on
2026-11-30, every call at effort `medium`. Everything tuned (lookup, H2 threshold, unsure flags) was
**tuned on fixture 01 only**, so the fixture 02 column is the fair comparison. "LI" counts
look-identical blocks (`infested_X`=`X`, `waxed_X`=`X`, `petrified_oak_slab`=`oak_slab`) as correct.
F-H2 top-3 = the material top 3 composed with the shape answer. Full tables:
[eval/RESULTS_FG.md](eval/RESULTS_FG.md).

**H was proposed after the fixture 02 results of F and G were seen** (the lookup's material beat call
2's on both fixtures), so its fixture 02 number is not a clean held-out result. H2's threshold was
tuned on fixture 01 only, after that.

| Condition | Top-1 strict | Top-1 LI | Top-3 strict | Top-3 LI | Candidate recall | Fixture 02 top-1 strict | Cost (192 tiles) |
|---|---|---|---|---|---|---|---|
| A. no reference pictures | 18.2% | 19.8% | 36.5% | 38.5% | 47.4% | 15.6% | $0.0375 |
| B. flat 16x16 textures | 27.1% | 29.2% | 41.1% | 43.8% | 47.4% | 25.0% | $0.0454 |
| C. 128x128 block pictures | 28.1% | 29.2% | 41.7% | 44.3% | 47.4% | 30.2% | $0.0453 |
| D. texture lookup only, no model | 32.8% | 32.8% | 55.2% | 56.2% | — | 36.5% | $0.0000 |
| E. lookup top 10 + Haiku top 3, Haiku chooses with 128x128 pictures | 49.0% | 50.5% | 71.4% | 74.0% | 81.2% | 53.1% | $0.0451 |
| **F. material + shape, Claude Haiku (both calls)** | 62.0% | 64.1% | 83.9% | 86.5% | 94.8% | 63.5% | $0.1058 |
| **G. material + shape, Claude Sonnet (both calls)** | 78.1% | 80.7% | 88.0% | 90.6% | 95.3% | 84.4% | $1.9270 |
| **H. lookup material + Haiku shape, no material call** | 81.8% | 84.4% | 85.4% | 88.0% | 90.1% | 90.6% | $0.0532 |
| **H2. as H, Haiku decides between the lookup's top 5 when the top two are close** | 82.8% | 85.4% | 85.9% | 88.5% | 90.1% | 90.6% | $0.0557 |

Candidate recall: A-E = true block among the options; F-H2 = true material among the options (H:
the lookup's top 5). E's cost is its choosing call only (its first call, shared with A-C, cost
$0.0436); F-H2 include all their calls and prompt-cache writes. H2 made the material call on 6 of
96 fixture-01 tiles at its threshold (`eval/H2.md`).

Material and shape separately (exact = final block ID right):

| Condition | Fixture | Exact block | Material | Material top-3 | Shape (cube = pillar) |
|---|---|---|---|---|---|
| F | 01 | 60.4% | 69.8% | 88.5% | 81.2% |
| F | 02 | 63.5% | 63.5% | 91.7% | 93.8% |
| G | 01 | 71.9% | 81.2% | 90.6% | 86.5% |
| G | 02 | 84.4% | 85.4% | 97.9% | 94.8% |
| H | 01 | 72.9% | 78.1% | 83.3% | 81.2% |
| H | 02 | 90.6% | 90.6% | 94.8% | 93.8% |
| H2 | 01 | 75.0% | 80.2% | 84.4% | 81.2% |
| H2 | 02 | 90.6% | 90.6% | 94.8% | 93.8% |

### Shape wall

`eval/shape_wall_layout.json`: 4 stone materials (polished_tuff, tuff_bricks, cobblestone,
stone_bricks) as cube, stairs, slab and wall, and 4 woods (pale_oak, spruce, oak, dark_oak) as
planks, stairs, slab, fence and trapdoor: 36 cells. Two screenshots from the same spot: **plain**
(daylight) and **night** (midnight). No shader screenshot was tested.

| Screenshot | Method | Material | Shape (cube = pillar) | Exact block | Material top-3 | Cost (36 cells) |
|---|---|---|---|---|---|---|
| plain | F (Haiku) | 58.3% | 77.8% | 50.0% | 69.4% | $0.0198 |
| plain | G (Sonnet) | 66.7% | 80.6% | 52.8% | 77.8% | $0.3567 |
| plain | H (Haiku) | 33.3% | 77.8% | 25.0% | 44.4% | $0.0098 |
| plain | H2 (Haiku) | 36.1% | 77.8% | 27.8% | 44.4% | $0.0105 |
| night | F (Haiku) | 11.1% | 55.6% | 5.6% | 13.9% | $0.0191 |
| night | G (Sonnet) | 8.3% | 72.2% | 5.6% | 11.1% | $0.3575 |
| night | H (Haiku) | 0.0% | 55.6% | 0.0% | 0.0% | $0.0091 |
| night | H2 (Haiku) | 2.8% | 55.6% | 0.0% | 5.6% | $0.0114 |

What the per-shape and per-material breakdowns (in `eval/RESULTS_FG.md`) show:

- **Plain:** every method gets the cubes right (88-100% exact) and F and G most stairs (88% and
  75%). Slabs are recognised as slabs (100% shape) but often get the wrong material. Open trapdoors
  seen face-on are called "cube" (F: 4 of 4; G: 2 of 4), and half the fences are called something
  else (F: "pillar" twice; G: "wall" and "door").
- **The lookup is the weak part on the wall.** For stairs, slabs, walls and fences the box holds a
  lot of black backdrop, and a non-cube shape switches the lookup to colour over the whole box, so
  H and H2 (lookup decides) drop to 25-28% exact while F and G (model decides) reach 50-53%. On the
  ground-truth fixtures (full faces) it is the other way round.
- **Night:** shapes are still mostly recognised (cubes and slabs 100% for every method, G gets all 8
  stairs), but the material is almost always wrong (0-11%) for every method.

The first shape-wall fixtures were built from marker clicks that landed on each marker's top or
bottom face, about half a block from the front face, so every box sat half off its block. The clicks
were moved to the front-face centres automatically (`app/markers.py`, 29-67 px per marker, checked
by drawing the boxes over both screenshots); the original fixtures are kept as
`samples/fixture_shape_wall_*.clicked.json`, and the `/fixture` page now snaps the same way.

### Material lookup

Material recall (true material in the top k), settings tuned on fixture 01
([eval/LOOKUP_MATERIAL.md](eval/LOOKUP_MATERIAL.md)):

| Lookup | 01 @1 | 01 @5 | 01 @10 | 02 @1 | 02 @5 | 02 @10 |
|---|---|---|---|---|---|---|
| **colour + pattern, every face (used)** | 81.2% | 89.6% | 91.7% | **91.7%** | **95.8%** | **96.9%** |
| colour + pattern, stored side face only | 81.2% | 87.5% | 89.6% | 92.7% | 96.9% | 97.9% |
| colour only | 51.0% | 81.2% | 84.4% | 72.9% | 92.7% | 94.8% |
| pattern only | 77.1% | 81.2% | 81.2% | 79.2% | 86.5% | 87.5% |
| old per-block colour lookup (D), per material | 36.5% | 66.7% | 82.3% | 37.5% | 74.0% | 80.2% |

The extra faces cannot show their main benefit here: both fixtures show only side faces. On them
the extra faces change recall by at most about 2 points either way.

**Why per-pixel matching scored only 14.6% @1** ([eval/PIXEL.md](eval/PIXEL.md)): mainly **crop
offset**. The fixture crops sit about 2.25 texels off the block grid, and the old method only tried
shifts of one texel. Pixels from the neighbouring block or the sky at the crop edges did the rest.
Searching shifts up to 3 texels and ignoring a 3-texel margin raises per-pixel strict @1 on
fixture 01 from 14.6% to 68.8%. A wrong face texture explained a few tiles (observer front, crafting
table side); rotation, mirroring and the resize method changed little.

### Unsure flag

Tuned on fixture 01 to catch at least 80% of wrong answers with the fewest flags; held out on
fixture 02 and both walls. Trade-off curves in [eval/UNSURE.md](eval/UNSURE.md). Each cell: share of
wrong answers caught / share of tiles flagged.

| Method | Rule | Fixture 02 | Plain wall | Night wall |
|---|---|---|---|---|
| F | lookup and model disagree, or lookup distance > 0.2567, or no such block | 94.3% / 42.7% | 88.9% / 75.0% | 100% / 100% |
| G | the above (distance > 0.35015), or material or shape confidence < 0.55 | 93.3% / 36.5% | 100% / 86.1% | 100% / 100% |
| H | shape confidence < 0.4, or the lookup's top two within 0.1248, or no such block | 88.9% / 36.5% | 96.3% / 77.8% | 86.1% / 86.1% |
| H2 | shape confidence < 0.4, or the lookup's top two within 0.12935, or no such block | 88.9% / 38.5% | 96.2% / 80.6% | 86.1% / 86.1% |

Haiku's confidences did not help F's flag (tuned off); the raw lookup distance kept its place for F
and G. Fixture 02 has few wrong answers for H and H2 (9 each), so their 88.9% is 8 of 9.

## Known limits

- **No shader screenshot was tested.** The second lighting condition is a night screenshot instead.
- **Night lighting defeats material recognition** for every method (0-11% material on the night wall).
- **Two ground-truth fixtures, both flat walls of side faces** seen head-on in daylight, with crops
  offset from the block grid. No number exists for top views or texture packs. One run per
  condition, no variance estimate; the shape wall has 36 cells per screenshot.
- **The methods rank differently on the fixtures and on the wall.** H/H2 are best on the fixtures
  (full faces) and worst on the wall (partial shapes); the app default follows the wall rule.
- **H was designed after seeing fixture 02**, so its fixture 02 score is optimistic.
- **The colour-only fallback includes the background.** For slabs, stairs, posts and trapdoors the
  box holds backdrop pixels, which the lookup scores as part of the block.
- **Open trapdoors seen face-on are mostly read as cubes, and half the fences as pillars, walls or doors.**
- **Look-alike materials are counted wrong.** A log's side and the matching wood block look the same
  (`oak_log` vs `oak_wood`), as do `infested_X`/`waxed_X` and `X`. Strict scores count these as
  errors; the lookup always prefers the plain block.
- **Flat textures with little pattern** (iron block, some concrete) rely on colour alone.
- **The lookup margin (4 texels) hides edge detail**, e.g. the bark ring of a log top; not
  measurable on side-face fixtures.
- **The unsure flag flags about 37-45% of fixture tiles** to catch 89-94% of wrong answers, and
  nearly every tile on the night wall.
- **The page was not clicked through in a browser** for this PR; the API was tested on a live server
  and the page scripts were syntax-checked.
- **Suggest regions is coarse** (unchanged region finder).
- Only `redstone_wire` needed a tint; other biome colours are not modelled.
