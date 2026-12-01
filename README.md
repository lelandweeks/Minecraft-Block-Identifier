# Minecraft Block Identifier

Class project demo. Upload a Minecraft screenshot, drag a box around one block, and get the block
as **material + shape** (for example `tuff_bricks` + `stairs` = `tuff_brick_stairs`), with
confidences, a picture of the block, the reasons and an unsure flag. A separate eval measures accuracy
against hand-labelled ground truth.

Default: method **F** with **Claude Sonnet** (`APP_METHOD=F`, `APP_MODEL=claude-sonnet-5-5`), chosen on
27 hand-labelled boxes from a real build (below). Both are settings: change them in `.env` or the
environment, no code edits.

## How a block is chosen (method F, the default)

1. **Lighting, once per screenshot** (`app/light.py`). **Auto-exposure:** one gain for the whole
   screenshot (99th-percentile luminance brought to 240, gain 1-4, never per box), applied before the
   lookup and before any image goes to the model. **Calibrate (optional):** press Calibrate, box a
   block you know and pick its ID; the page computes per-channel factors that map that block onto its
   texture's mean colour and applies them to every later box of the screenshot. A banner shows the
   gain and "Calibration active ... Clear calibration".
2. **You draw a box** around one block or one visible face. (A single click identifies a square of
   the click-size slider instead.) The page sends the screenshot region 3x the box size.
3. **Call 1, shape and first guesses.** A cached block first shows **one labelled example picture per
   shape** (11 shapes, from the 128x128 block pictures) and one guidance sentence (an open trapdoor
   seen face-on is a thin panel; a fence post is thinner than a pillar). Then the model sees a context
   view (3x the box, box outlined in red) and the box enlarged with nearest-neighbour, and answers
   with a **shape** from the fixed list, a confidence, up to **3 material guesses** and one sentence.
4. **Foreground mask** (`app/mask.py`, no API call). The box's pixels are clustered by colour in Lab
   (k-means, 3 groups, groups closer than ΔE 15 merged). The **block** is the group that dominates the
   centre; the **background** is any other group whose edge-touching patches cover at least 10% of the
   box. No colour is hard-coded.
5. **Texture lookup** (`app/matlookup.py`, no API call). Every material (808) is indexed with every
   distinct face texture of itself and its shape variants. Each face is scored by **colour** (Lab mean
   + histogram) **on block pixels only**, plus **pattern** (normalised cross-correlation, shifts up to
   3 texels, a 4-texel margin ignored) only where the contiguous block region is large enough. No
   rotations or mirror images. A material's distance is its best face.
6. **Call 2, material.** The model sees the box again plus the options: the lookup's top 10 and its
   own 3 guesses (de-duplicated, at most 13). Each option is shown as its flat face texture and its
   128x128 block picture. It returns the top 3 materials with confidences and one sentence.
7. **Final block = material + shape** (`app/shapes.py compose`). If that combination does not exist,
   the material's base block is returned and marked unsure: "no fence exists for tuff_bricks".
8. **Unsure flag**: the lookup and the model disagree, the lookup's best match is farther than
   0.35015, the material or shape confidence is below 0.55, the combination does not exist, or the
   block pixels are **too dark** (luminance below 21 after correction). This is PR #3's rule for F
   with Sonnet ([eval/UNSURE.md](eval/UNSURE.md)), **not retuned** for the PR #4 pipeline.

### Methods and models

`APP_METHOD` picks the method, `APP_MODEL` the model for every call of it (empty = the method's own
model, Claude Haiku). `G` is the old name for F with Sonnet.

| `APP_METHOD` | What | Cost per box, Haiku | Cost per box, real build |
|---|---|---|---|
| `F` (default) | steps 1-8 | $0.00051 | Haiku $0.00057, **Sonnet $0.0106**, Opus $0.0280 |
| `H` | steps 1-5 and 7: material = the lookup's top material, no call 2 | $0.00024 | Haiku $0.00029 |
| `H3` | as H when call 1 says cube **and** the mask fills at least 75% of the box; otherwise F | $0.00037 | Haiku $0.00044 |
| `H2` | as H, but call 2 picks among the lookup's top 5 when its top two are within 0.0297 (PR #3) | $0.00029 | not run |
| `E`, `D` | old (PR #2): lookup + Haiku picks a block ID / lookup only | ~$0.0005 / $0 | not run |

"Cost per box, Haiku" = fixture 02 + plain wall average from `eval/RESULTS_V4.md` (H2: PR #3).
Models: `claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5` (prices in `app/client.py`).

**Why F with Sonnet is the default.** Your rule for the real-build test: best exact block on the 27
labelled boxes; within 1 box, the cheaper wins. F with Opus got 12, F with Sonnet 11 (within 1 box,
about 1/3 of Opus's cost per box), F with Haiku 5, H3 3, H 0. Before that test, the rule "best exact
averaged over fixture 02 and the plain wall, within 2 points the cheaper" had picked **H** (Haiku), and
PR #3's rule had picked F with Haiku. **F with Sonnet has not been run on the fixtures or shape walls
with the PR #4 pipeline**, so there is no fixture number for the default.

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
plus name rules for the 92 IDs the database lacks. The real-build screenshots and their labels stay
in the git-ignored `samples/`.

## Run steps

```bash
python3.11 -m pip install -r requirements.txt
cp .env.example .env          # then put your real ANTHROPIC_API_KEY in .env
python3.11 -m pytest -q       # no API calls
python3.11 -m uvicorn app.main:app --port 8000
# open http://127.0.0.1:8000          identifier
# open http://127.0.0.1:8000/score    label a real screenshot for the scored test (no model calls)
# open http://127.0.0.1:8000/fixture  build a shape-wall fixture from a screenshot
```

Settings (`.env` or environment): `APP_METHOD`, `APP_MODEL`; spend ceilings `SPEND_CEILING_USD`
(all-time total), `HAIKU_CEILING_USD`, `SONNET_CEILING_USD`, `OPUS_CEILING_USD` (all-time per model,
in `cache/spend.json`). A call over a ceiling is refused with a message.

Using the app: **drag a box** around one block. Every identified spot stays as a marker; click it for
the final block and its picture, the material top 3 and the matched face, the shape with its
confidence, both reasons, and whether it is unsure and why. **Calibrate** (see step 1) corrects the
colour of a shaded or night screenshot. **Show unsure blocks** highlights unsure markers; the
**Inventory** counts final blocks.

Scored test on your own screenshots: on `/score` upload a screenshot, drag a box, type the true block
ID; each label saves to `samples/fixture_real_<name>.json`. Then:

```bash
python3.11 -m eval.run_real                                   # the app default
python3.11 -m eval.run_real --method F --model claude-opus-5-5
python3.11 -m eval.run_real --method F --model claude-opus-5-5 --light cal   # + one calibration click per screenshot
python3.11 -m eval.run_real report                            # rebuild eval/REAL.md, no API calls
```

Other evals (responses cached in `cache/`, so reruns only pay for new calls; every run prints a smoke
test and the projected cost first): `eval.run_v4` (F/H/H3 on the fixtures and walls,
`eval/RESULTS_V4.md`), `eval.mask_eval`, `eval.light_eval`, `eval.unsure_v4`, `eval.rot_check`,
`eval.same_texture` (no API), and PR #3's `eval.run_fg`, `eval.unsure_fg`.

## Measured results

### Real build (the only real-build result)

**27 boxes on 4 screenshots of one build (Crimson Hearth, a shader-lit house), labelled by hand on
`/score`. A small sample: one box is 3.7 points.** Auto-exposure, no calibration, effort `medium`,
one run per method. Full per-box table: [eval/REAL.md](eval/REAL.md).

| Method | Material | Material top 3 | Shape | Exact block | Wrong flagged | Boxes flagged | Cost per box |
|---|---|---|---|---|---|---|---|
| F, Opus | 51.9% | 70.4% | 81.5% | **44.4%** (12) | 15 of 15 | 27 of 27 | $0.02803 |
| **F, Sonnet (default)** | 48.1% | 66.7% | 70.4% | **40.7%** (11) | 15 of 16 | 26 of 27 | $0.01059 |
| F, Haiku | 22.2% | 44.4% | 66.7% | 18.5% (5) | 22 of 22 | 27 of 27 | $0.00057 |
| H3, Haiku | 14.8% | 48.1% | 66.7% | 11.1% (3) | 22 of 24 | 25 of 27 | $0.00044 |
| H, Haiku | 0.0% | 33.3% | 66.7% | 0.0% (0) | 23 of 27 | 23 of 27 | $0.00029 |

The default was picked on these same 27 boxes, so its 40.7% is an optimistic estimate. The lookup
fails on this build: its top material is right on 0 of 27 boxes. The true material is often second,
behind a bed, banner, redstone wire, chain or froglight, under the shader's warm light. Methods
where the lookup decides (H, H3) fall furthest.

**Calibration on the real build** (F with Opus, the best method; one click per screenshot on a
labelled cobblestone box, left out of scoring; the 4th screenshot has no cobblestone or andesite
box and is left out): exact block **7 → 9 of 18**, material 44.4% → 61.1%, shape 83.3% → 77.8%.
4 boxes became right and 2 became wrong. One run each, so part of the change may be run-to-run
variation in the model's answers.

### Fixtures and shape walls (Claude Haiku, PR #4 pipeline)

192 tiles from the two sanctioned ground-truth fixtures (96 each, full side faces in daylight) and
the 36-cell shape wall (4 stone materials as cube/stairs/slab/wall, 4 woods as
planks/stairs/slab/fence/trapdoor) in daylight (**plain**) and at midnight (**night**, scored on 35
cells: the polished_tuff cube is the calibration block). Everything tuned was **tuned on fixture 01
only** (night: not used). Mask, auto-exposure, shape examples, no rotations. Full tables:
[eval/RESULTS_V4.md](eval/RESULTS_V4.md).

| Set | Method | Material | Shape | Exact | Exact (look-identical) | Exact (same visible texture) | Material calls | Cost per box |
|---|---|---|---|---|---|---|---|---|
| fixture 01 (96) | F | 65.6% | 84.4% | 57.3% | 60.4% | 60.4% | 96 of 96 | $0.00051 |
| fixture 01 (96) | H | 84.4% | 84.4% | 76.0% | 81.2% | 81.2% | 0 of 96 | $0.00024 |
| fixture 01 (96) | H3 | 84.4% | 84.4% | 75.0% | 80.2% | 80.2% | 20 of 96 | $0.00029 |
| fixture 02 (96) | F | 67.7% | 97.9% | 67.7% | 67.7% | 67.7% | 96 of 96 | $0.00051 |
| fixture 02 (96) | H | 90.6% | 97.9% | 90.6% | 90.6% | 90.6% | 0 of 96 | $0.00024 |
| fixture 02 (96) | H3 | 86.5% | 97.9% | 86.5% | 86.5% | 86.5% | 28 of 96 | $0.00032 |
| plain wall (36) | F | 58.3% | 83.3% | 52.8% | 52.8% | 52.8% | 36 of 36 | $0.00051 |
| plain wall (36) | H | 58.3% | 83.3% | 44.4% | 44.4% | 44.4% | 0 of 36 | $0.00024 |
| plain wall (36) | H3 | 58.3% | 83.3% | 50.0% | 50.0% | 50.0% | 25 of 36 | $0.00043 |
| night wall (35) | F | 5.7% | 71.4% | 5.7% | 5.7% | 5.7% | 35 of 35 | $0.00052 |
| night wall (35) | H | 2.9% | 71.4% | 2.9% | 2.9% | 2.9% | 0 of 35 | $0.00024 |
| night wall (35) | H3 | 8.6% | 71.4% | 8.6% | 8.6% | 8.6% | 26 of 35 | $0.00045 |

Exact = strict block ID. Look-identical = the hand-written list (`infested_`, `waxed_`,
`petrified_oak_slab`). Same visible texture = same shape and pixel-identical side faces, generated
from the face textures (`eval/same_texture.py`, e.g. `oak_log` = `oak_wood`). For reference, PR #3's
F with Sonnet (no mask, no exposure, no examples) scored 84.4% exact on fixture 02 and 52.8% on the
plain wall ([eval/RESULTS_FG.md](eval/RESULTS_FG.md)).

**Night wall with one calibration click** (exact, 35 cells; none → auto-exposure → + calibration):
F 5.7% → 5.7% → 51.4%; H 0.0% → 2.9% → 42.9%; H3 5.7% → 8.6% → 48.6%.

### What each PR #4 change did

**Foreground mask** (lookup material recall @1 / @5 / @10, [eval/MASK.md](eval/MASK.md)):

| Set | Before (PR #3 lookup) | After (masked) |
|---|---|---|
| fixture 01 | 78.1 / 85.4 / 86.5 | 81.2 / 89.6 / 91.7 |
| fixture 02 | 90.6 / 94.8 / 96.9 | **89.6** / 95.8 / 96.9 |
| plain wall | 33.3 / 47.2 / 47.2 | 52.8 / 69.4 / 69.4 |
| night wall | 0.0 / 5.6 / 5.6 | 0.0 / 5.6 / 5.6 |

Fixture 02 @1 is 1 tile lower. One rule was added after the first masked run had lowered it by 2.
The rule was diagnosed on fixture 01 only.

**Lighting** ([eval/LIGHT.md](eval/LIGHT.md)): the auto-exposure target was tuned on fixture 01 and the plain
wall. Gains: fixture 01 ×1.28, fixture 02 ×1.30, plain ×1.10, night ×2.67. On the night wall the
lookup's @1 goes 0.0% (none) → 2.9% (auto) → 57.1% (+ calibration). The night calibration factors
are R 1.19, G 1.19, B 0.66, which removes the moonlight's blue cast. "Too dark" flags 0 fixture
boxes and 7 cells on each wall.

**Shape examples** (call-1 shape, before → after): fixture 01 81.2% → 84.4%, fixture 02 95.8% → 97.9%,
plain wall 72.2% → 83.3%, night wall 68.6% → 71.4%. The gains are stairs (plain 6/8 → 8/8) and walls
(plain 2/4 → 3/4). Trapdoors moved only 0/4 → 1/4 on each wall, and fences did not improve.

**Rotations and mirroring removed** from the pattern score: H and H3 move by one tile either way on
each fixture. F loses 3 tiles on fixture 01.

### Unsure flag

Each method's flag was tuned on fixture 01 to catch at least 80% of wrong answers with the fewest
flags, then checked on fixture 02 and both walls ([eval/UNSURE_V4.md](eval/UNSURE_V4.md)). Cells
show wrong answers flagged / boxes flagged.

| Method | Fixture 02 | Plain wall | Night wall | Real build |
|---|---|---|---|---|
| H (Haiku) | 8 of 9 / 24 of 96 | 17 of 20 / 23 of 36 | 31 of 34 / 32 of 35 | 23 of 27 / 23 of 27 |
| H3 (Haiku) | 12 of 13 / 34 of 96 | 15 of 18 / 25 of 36 | 29 of 32 / 32 of 35 | 22 of 24 / 25 of 27 |
| F (Sonnet), PR #3 rule | not run | not run | not run | 15 of 16 / 26 of 27 |

On the real build the default's flag marks 26 of 27 boxes, so it tells you almost nothing there.

### Earlier results

PR #2 and #3 (conditions A-H2, the unmasked lookup, the per-pixel diagnosis, the lookup tuning):
[eval/RESULTS.md](eval/RESULTS.md), [eval/RESULTS_FG.md](eval/RESULTS_FG.md),
[eval/LOOKUP_MATERIAL.md](eval/LOOKUP_MATERIAL.md), [eval/PIXEL.md](eval/PIXEL.md),
[eval/UNSURE.md](eval/UNSURE.md).

## Known limits

- **The real-build result is 27 boxes from one build**, and the default was chosen on those same
  boxes. Opus (12) and Sonnet (11) are one box apart. Sonnet and Opus answers vary from run to run,
  and each condition ran once.
- **The default has no fixture or wall number.** F with Sonnet was not run with the PR #4 pipeline
  on them, and its unsure rule is PR #3's, not retuned. On the real build it flags 26 of 27 boxes.
  The Opus rule is F's Haiku rule and is not tuned for Opus.
- **The default spends Sonnet money from the same ledger as the evals.** $0.71 is left under
  `SONNET_CEILING_USD`, about 67 boxes at $0.0106 per box. After that every Sonnet call is refused.
  Raise the ceiling or set `APP_MODEL=claude-haiku-5-5`.
- **The lookup breaks on shader lighting.** On the real build its top material is right on 0 of 27
  boxes. Its candidates are not restricted by shape, so beds, banners, redstone wire and chains can
  outrank the block. Calibration helped Opus by a net 2 boxes of 18. The lookup alone was not
  re-scored with calibration on the real build.
- **Night needs calibration.** Without a calibration click, every method is at 3-9% exact on the night wall.
- **The mask lowers fixture 02 lookup @1 by 1 tile.** Its constants were set by looking at mask pictures,
  not by maximising a score.
- **H vs H3 on the fixtures rests on 1-2 cells** (the rule flipped when rotations were removed).
- **Trapdoors and fences.** Face-on open trapdoors are mostly still called cubes (1 of 4 per wall).
  Fences are called pillars. On the real build, Opus called pale-oak trapdoors iron trapdoors.
- **"Too dark" also flags dark-oak cells and thin posts** whose mask kept the black backdrop.
- **The page shows the uncorrected screenshot.** Only the lookup and the model see the
  corrected one.
- **The two ground-truth fixtures are flat side-face walls in daylight.** No top views and no texture
  packs were tested.
- **Look-alike blocks count as wrong** in the strict score (`stripped_acacia_wood` for
  `stripped_acacia_log`). The same-visible-texture column counts them as right.

## Open decisions

1. **Keep F with Sonnet as the default?** It won on 27 real boxes at about 37x H's cost per box, but
   it has no fixture number. Running it on both fixtures and walls would cost about $2.80 of Sonnet
   (264 boxes at ~$0.0106).
2. **Retune the default's unsure flag.** On the real build it flags nearly everything. Tuning on
   fixture 01 needs about $1 of Sonnet.
3. **Restrict the lookup's candidates by shape** (no beds, banners, wire or chains for a cube box).
   This is likely the cheapest fix for H and H3 on real builds, and needs a new round.
4. **Ask for a calibration click on shaded screenshots?** It is the largest gain on the night wall.
   On the real build the gain was a net 2 of 18 boxes.
5. **More real-build labels.** Use other builds, and include a cobblestone or andesite box in every
   screenshot so each one can be calibrated.
