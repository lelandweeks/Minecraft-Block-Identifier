# Minecraft Block Identifier

Class project demo. Upload Minecraft screenshots of one build, drag a box around a block, and get the block
as **material + shape** (for example `tuff_bricks` + `stairs` = `tuff_brick_stairs`): the 3 most likely
blocks with pictures, the reasons, and an unsure flag. Blocks you confirm or correct become examples
for the rest of the build ([Project memory](#project-memory)). A separate eval measures accuracy
against hand-labelled ground truth; `/evals` shows every result.

Default: method **F** with **Claude Fable** (`claude-fable-5-2`), effort `medium`, **3 runs per box**,
majority answer, **memory on**. Every piece is a setting ([Settings](#settings)); no code edits needed.

## Held-out result (PR #9): a second build, 41 boxes

**The default got 26 of 41 held-out boxes exactly right (63.4%).** The 41 boxes are on 5 screenshots
of a second build (a cherry blossom house), labelled on `/score` while PR #9 was being built. Nothing was
tuned on it: every choice of PR #9 was made on the 58 Crimson Hearth boxes, the set was frozen in
`eval/real_sets.py` when labelling was finished, each configuration below ran once, and nothing was
changed afterwards.

**Learning from confirmed blocks** (one run per box, memory 6 examples, wording A; the first k labels
of a seeded random order are revealed as confirmed blocks and every remaining box is identified; two
orderings, summed; "memory off" is the same boxes without memory):

| k (labels confirmed) | Boxes scored | Exact, memory on | Exact, memory off | No-model baseline (nearest confirmed crop) |
|---|---|---|---|---|
| 0 | 41 | 27 (65.9%) | 27 (65.9%) | – |
| 5 | 72 | **47 (65.3%)** | 46 (63.9%) | 12 (16.7%) |
| 10 | 62 | **44 (71.0%)** | 42 (67.7%) | 13 (21.0%) |
| 20 | 42 | **29 (69.0%)** | 27 (64.3%) | 9 (21.4%) |
| all k > 0 | 176 | **120 (68.2%)** | 115 (65.3%) | 34 (19.3%) |

- **Memory helps where the block was already confirmed, and only there:** 51 of 56 with memory against
  42 of 56 without. On block types not yet confirmed it did slightly worse: 69 of 120 against 73.
- **The gain is small on this build:** +5 of 176 (+2.8 points), against +11 of 86 on the development
  boxes it was chosen on. Ordering 1 at k = 5 was one box worse with memory.
- **The no-model baseline (nearest confirmed crop) is far behind** (34 of 176): the model is doing the work.

| Builder rule (default, 41 boxes) | Wrong blocks left |
|---|---|
| Accepts every first guess | 15 |
| Checks only the 5 flagged boxes | 13 |
| Checks all three guesses on every box | 10 |

A check fixes a box only if the true block is among the three guesses shown. Flags and the model's own
score: [Evals](#evals-pr-9). Full tables: [eval/LEARNING.md](eval/LEARNING.md), [eval/EVALS6.md](eval/EVALS6.md).

## Held-out result, PR #5 (Crimson Hearth; now development data)

**The default got 15 of 31 held-out boxes exactly right (48.4%).** The 31 boxes are on 3 screenshots
of a real build (Crimson Hearth, a shader-lit house) that no choice in this project was made on. They
were labelled by hand on `/score`. The three configurations below were fixed before any held-out result
was seen, and nothing was changed afterwards. Each configuration ran once (the vote: three runs).
Per-box table: [eval/HELDOUT.md](eval/HELDOUT.md).

| Configuration | Material | Material top 3 | Shape | Exact block | Cost per box |
|---|---|---|---|---|---|
| **New default: F, Claude Fable, 3 votes** | 51.6% | 71.0% | 74.2% | **48.4%** (15 of 31) | $0.1105 |
| F, Claude Fable, one run | 51.6% | 74.2% | 74.2% | **48.4%** (15 of 31) | $0.0382 |
| Old default (PR #4): F, Claude Sonnet, one run | 38.7% | 45.2% | 67.7% | **35.5%** (11 of 31) | $0.0105 |

**Unsure flag of the default:** a box is flagged when its 3 runs do not all agree on both material
and shape. On the held-out boxes it flagged **4 of 31 boxes and caught 3 of the 16 wrong answers
(19%)**.

| Runs agreeing (material and shape) | Boxes | Right | Wrong |
|---|---|---|---|
| 3 of 3 | 27 | 14 | 13 |
| 2 of 3 | 3 | 0 | 3 |
| all different | 1 | 1 | 0 |

In plain terms:
- **Fable beats Sonnet** by 4 boxes.
- **Voting added nothing to accuracy:** 15 of 31 with or without it, at about 3x the cost.
- **Most wrong answers were the same in all three runs**, so agreement is a weak warning:
  - pale-oak trapdoors → `iron_trapdoor`;
  - `andesite` → `purpur_block`;
  - `cobblestone` → `pink_concrete_powder` under the shader's light;
  - `red_sandstone` → `red_sandstone_wall`.

## What the numbers mean

- **Small sample.** On 31 boxes, one box is 3.2 points. The held-out boxes are from the same build as
  the development boxes (other views of the same house), so this is not a measure on other builds,
  texture packs or lighting.
- **Every choice was made on 27 development boxes** (4 other screenshots of the same build). These
  include the model, the settings, the vote and the unsure rule. On those 27 boxes:
  - Fable got 19 (70.4%); on the held-out boxes 15 of 31 (48.4%);
  - the vote got 18 (66.7%);
  - the vote's flag caught 6 of 9 wrong answers.

  The drop shows how optimistic numbers are when they are measured on the boxes they were chosen on.
- **Cost per box of the default: $0.1105** on the held-out boxes (3 runs; $0.1097 on the development
  boxes). With `APP_PALETTE=1` (off by default since the compact page) the app also runs one palette
  pass per uploaded screenshot, about $0.04 with Fable (4 development screenshots: $0.040-0.044 each).
  - With the app's $15 cap, that is about 130 boxes.
  - `APP_VOTES=1` gives the same held-out accuracy at $0.038 per box, without the agreement flag.

### Development set (27 boxes, 4 screenshots)

One run each. Full tables and per-box answers: [eval/REAL_DEV.md](eval/REAL_DEV.md).

**Single changes to the PR #4 default (F with Claude Sonnet).** A change was kept only if it gained
2 or more boxes; none did, so item 3 used the PR #4 configuration unchanged.

| Change | Material | Material top 3 | Shape | Exact | Δ | Cost per box |
|---|---|---|---|---|---|---|
| none (baseline, F Sonnet) | 48.1% | 66.7% | 70.4% | **40.7%** (11) | | $0.0106 |
| effort high | 40.7% | 55.6% | 70.4% | **33.3%** (9) | -2 | $0.0120 |
| palette pass given as a hint | 29.6% | 59.3% | 70.4% | **25.9%** (7) | -4 | $0.0132 |
| whole screenshot in the shape call | 48.1% | 77.8% | 88.9% | **44.4%** (12) | +1 | $0.0117 |
| 20 material options instead of 13 | 40.7% | 63.0% | 70.4% | **37.0%** (10) | -1 | $0.0118 |
| lookup candidates filtered by shape | 48.1% | 63.0% | 70.4% | **40.7%** (11) | 0 | $0.0107 |

The shape filter drops materials whose blocks are all shape "other" (beds, banners, wire, chains,
signs, plants) when the box's shape is cube, stairs, slab, wall, fence or pillar. With no model
calls, it raises the lookup's top-1 material from 0 to 3 of 27. Both shape walls are unchanged
([eval/SHAPE_FILTER.md](eval/SHAPE_FILTER.md)).

**Models** (F, the PR #4 configuration):

| Model | Material | Material top 3 | Shape | Exact | Cost per box |
|---|---|---|---|---|---|
| Claude Sonnet | 48.1% | 66.7% | 70.4% | **40.7%** (11) | $0.0106 |
| Claude Opus | 51.9% | 70.4% | 81.5% | **44.4%** (12) | $0.0280 |
| **Claude Fable** | 70.4% | 85.2% | 88.9% | **70.4%** (19) | $0.0383 |

**Vote of 3 (Fable):**
- the three single runs got 19, 18 and 17; the majority vote got 18, at $0.1097 per box;
- 3 of 3 agreed on 19 boxes, 16 of them right;
- 2 of 3 agreed on 8 boxes, 2 of them right.

**Choosing the default.** Your rule: best exact block among configurations under $0.25 per box;
within 1 box, the cheaper. It picked **F with Fable, one run** (19). You then chose the vote of 3
(18, within 1 box) before the held-out test, for its agreement flag, and accepted that the flag
misses the 75% target by one box on these 27 (6 of 9).

**Unsure flag** ([eval/UNSURE_REAL.md](eval/UNSURE_REAL.md)). Signals tried:
- material confidence;
- shape confidence;
- top-two material gap;
- whether the screenshot's palette contains the answer;
- vote agreement.

Tuned leave-one-screenshot-out (tune on 3 screenshots, test on the 4th):
- one run: 4 of 8 wrong answers caught with 6 flags;
- the vote: 6 of 9 caught with 7 flags.

Neither reached 75%, so nothing beat "flag everything" on the held-out folds. The default uses the
agreement-only flag you chose instead.

### Effort settings for Claude Sonnet before this round

Before PR #5, **the app and the eval ran Claude Sonnet at different effort settings**.
- **The evals** sent effort `medium` on every call (`eval/run_fg.py`, `eval/run_real.py`).
- **The app** sent no effort, so Sonnet used its own default, which is **`high`** for
  `claude-sonnet-5-5`. Claude Haiku 5.5 and Claude Opus 5.5 default to `medium`, so their numbers
  are not affected.

Numbers this affects (all measured at `medium`, none matching what the app actually ran):
- **PR #4's real-build result for its default, F with Sonnet** (11 of 27, $0.0106 per box, its unsure
  flag numbers; [eval/REAL.md](eval/REAL.md) and the PR #4 README). The closest measurement of the PR #4 app
  as it ran is this round's "effort high" row: **9 of 27, $0.0120 per box**.
- **PR #3's method G** (F with Sonnet on both calls) on the fixtures and shape walls, and its F with
  Sonnet unsure rule ([eval/RESULTS_FG.md](eval/RESULTS_FG.md), [eval/UNSURE.md](eval/UNSURE.md)).
  They apply to the app only when `APP_METHOD=G` or `APP_MODEL=claude-sonnet-5-5` was set.
- **The "old default" row of the held-out table** is the eval's configuration (`medium`), not the
  PR #4 app's `high`.

The app now sends `APP_EFFORT` (default `medium`) on every call, so app and eval match.

## How a block is chosen (the default)

1. **Upload, once per screenshot.** The page sends the whole screenshot to the server once.
   - **Auto-exposure** (`app/light.py`): one gain for the whole screenshot (99th-percentile luminance
     brought to 240, gain 1-4, never per box), applied before the lookup and before any image goes to
     the model.
   - **Palette pass** (`APP_PALETTE=1`, off by default): one Fable call lists up to 25 blocks the
     build likely uses. The page no longer shows it. It is not given to the box calls
     (`APP_PALETTE_HINT=0`): as a hint it cost Sonnet 4 of 27 boxes.
   - **Calibration** (`/api/calibrate`): per-channel factors from a block you know. The route still
     works; the page no longer has the button (the control is kept hidden in `index.html`).
2. **You draw a box** around one block or one visible face. (A single click identifies a square of
   `CLICK_CROP_PX`, default 64 screenshot pixels, instead.)
3. **Call 1, shape and first guesses.** A cached block first shows one labelled example picture per
   shape (11 shapes). Then the model sees a context view (3x the box, box outlined in red) and the box
   enlarged, and answers with a **shape**, a confidence, up to **3 material guesses** and one sentence.
4. **Foreground mask** (`app/mask.py`, no API call): the box's pixels are clustered by colour in Lab.
   The block is the group that dominates the centre; edge-touching groups are background.
5. **Texture lookup** (`app/matlookup.py`, no API call): every material (808) is scored by colour on
   block pixels, plus pattern where the block region is large enough.
6. **Call 2, material.** The model sees the box again plus 13 options: the lookup's top 10 and its own
   3 guesses, each as its face texture and its block picture. It returns the top 3 materials with
   confidences and one sentence.
7. **Final block = material + shape** (`app/shapes.py compose`). If that combination does not exist,
   the material's base block is returned and marked unsure.
8. **Steps 3-7 run 3 times** (the same requests, independent answers; `APP_VOTES`). The majority
   material and the majority shape give the final block (on a three-way tie, the first run's). The
   result panel shows:
   - the 3 most likely final blocks (each of the material top 3 with the voted shape; confidence =
     material x shape);
   - "3 of 3 runs agree";
   - then the material and shape detail.
9. **Unsure flag:** the 3 runs do not all agree on both material and shape. With `APP_VOTES=1`, Fable
   uses the rule tuned on the 27 boxes instead: shape confidence < 0.55 or top-two material gap
   < 0.15.

### Methods and models

`APP_METHOD` picks the method and `APP_MODEL` the model for every call of it. An empty `APP_MODEL`
means the method's own model, Claude Haiku.

| `APP_METHOD` | What | Cost per box on the real build |
|---|---|---|
| `F` (default) | steps 1-8 | Haiku $0.00057, Sonnet $0.0106, Opus $0.0280, **Fable $0.0383 per run** |
| `H` | material = the lookup's top material, no call 2 | Haiku $0.00029 |
| `H3` | as H when call 1 says cube **and** the mask fills at least 75% of the box; otherwise F | Haiku $0.00044 |
| `H2` | as H, but call 2 decides close calls (PR #3) | not run |
| `E`, `D` | old (PR #2): lookup + Haiku picks a block ID / lookup only | not run |

Models: `claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5`, `claude-fable-5-2` (prices in
`app/client.py`).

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

### Settings

`.env` or environment. The defaults are the configuration chosen above.

| Setting | Default | What |
|---|---|---|
| `APP_METHOD` | `F` | method |
| `APP_MODEL` | `claude-fable-5-2` | model for every call of the method |
| `APP_EFFORT` | `medium` | effort for every call |
| `APP_VOTES` | `3` | runs per box; majority material and majority shape |
| `APP_PALETTE` | `0` | palette pass on upload (not shown on the page) |
| `APP_PALETTE_HINT` | `0` | also give the palette to every box's calls as a hint |
| `APP_CONTEXT` | `0` | whole screenshot (downscaled, box outlined) in the shape call |
| `APP_OPTIONS` | `13` | material options in call 2 |
| `APP_SHAPE_FILTER` | `0` | drop "other"-shape materials from the lookup for building shapes |
| `APP_LEDGER`, `APP_CEILING_USD` | `cache/app_spend.json`, `15` | the app's own spend ledger and cap |
| `SPEND_LEDGER`, `SPEND_CEILING_USD` | `cache/spend_key2.json`, `25` | the evals' ledger and cap |
| `HAIKU_` / `SONNET_` / `OPUS_` / `FABLE_CEILING_USD` | unset | optional per-model caps (evals) |

The app checks its spend against the cap on every call, but the page shows nothing about it until the
cap is reached. Then every model call is refused, the line under the top bar shows "Spend cap reached"
at its right end (hover it for the amount and how to raise the cap) and the result panel says so.

Using the app (the page fits one window from 700px wide; only the result panel scrolls):
- The line under the top bar gives the scope: Minecraft Java Edition with default textures; answers are
  estimates. Until a marker is selected the panel also says how often the first guess was right in
  testing (about half the time on a real build: 15 of 31 held-out boxes).
- **Drag a box** around one block. A single click uses a fixed square and is less accurate; the
  panel says so until the first marker exists. The marker shows a spinner and the panel says
  "Identifying…"; a voted box takes several seconds.
- Every identified spot stays as a numbered marker. The panel shows the selected spot: its crop,
  whether the runs agree (for example "3 of 3 runs agree"), and the 3 most likely blocks in words:
  the first guess plain, the other two "also possible". No percentages. A collapsed **Details**
  section has the raw numbers, labelled "model's own score (not checked against accuracy)", the
  shape and both reasons.
- **Unsure:** a marker is flagged when the 3 runs disagreed, or when the box is too dark (its block
  pixels average below `DARK_LUMA` = 21 after correction, `app/light.py`), even if the runs agree. The
  panel says which: "the 3 runs disagreed" or "too dark: try a daytime screenshot". The top bar always
  shows the count, for example "2 of 7 unsure". **Show unsure blocks** (on by default) colours them.
- **Pick the right block:** click one of the three guesses, or type any block ID (autocomplete from
  `/api/block_ids`). Picking another block shows "I had that wrong"; picking the first guess confirms
  it. Either way the marker becomes confirmed (solid green outline, check mark), is no longer
  counted as unsure, and the picked block is used in the marker list and the inventory. "Undo my
  pick" reverts. Picks stay in the browser only: nothing is sent to or saved on the server, and
  they are gone on reload.
- The marker list has one line per marker; click a line to select that marker. Under it,
  **Inventory** has one line per block type: how many markers, how many of them confirmed (✓) and
  how many unsure.
- The auto-exposure line sits in the bottom-left corner of the screenshot.
- Under 700px wide the panel moves below the screenshot.

Scored test on your own screenshots: on `/score` upload a screenshot, drag a box, type the true block
ID. Each label is saved to `samples/fixture_real_<name>.json` (git-ignored). Which screenshots are
development and which are held-out is fixed in `eval/real_sets.py`.

```bash
python3.11 -m eval.run_real                                   # the app's model, one run, development boxes
python3.11 -m eval.run_real --model claude-sonnet-5-5 --effort high --context 1 --options 20 --shape-filter 1 --palette 1
python3.11 -m eval.run_real --sample 1                        # an independent re-run (votes use samples 0-2)
python3.11 -m eval.run_real report                            # rebuild eval/REAL_DEV.md, no API calls
python3.11 -m eval.run_real --set heldout ...                 # held-out boxes; then python3.11 -m eval.report_heldout
```

Every run prints a 3-box smoke test and the projected cost first. Responses are cached in `cache/`, so
reruns only pay for new calls. Other evals: `eval.unsure_real`, `eval.shape_filter_eval` (no API),
PR #4's `eval.run_v4`, `eval.mask_eval`, `eval.light_eval`, `eval.unsure_v4`, and PR #3's `eval.run_fg`,
`eval.unsure_fg`.

## Earlier results

### Real build, PR #4 (the same 27 development boxes, PR #4 pipeline, effort `medium`)

[eval/REAL.md](eval/REAL.md). F with Opus 12, F with Sonnet 11 (the PR #4 default; see the effort note
above), F with Haiku 5, H3 3, H 0. Calibration (F with Opus, one click per screenshot on a cobblestone
box, 3 screenshots): exact 7 → 9 of 18.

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


PR #2 and #3 (conditions A-H2, the unmasked lookup, the per-pixel diagnosis, the lookup tuning):
[eval/RESULTS.md](eval/RESULTS.md), [eval/RESULTS_FG.md](eval/RESULTS_FG.md),
[eval/LOOKUP_MATERIAL.md](eval/LOOKUP_MATERIAL.md), [eval/PIXEL.md](eval/PIXEL.md),
[eval/UNSURE.md](eval/UNSURE.md), [eval/UNSURE_V4.md](eval/UNSURE_V4.md).

## Known limits

- **One build, 58 labelled boxes.** The held-out result is 31 boxes on 3 screenshots of the same house
  as the 27 development boxes. One box is 3.2 points. Each configuration ran once (the vote: three
  runs), and the models' answers vary from run to run: Fable's three runs on the development boxes
  got 19, 18 and 17.
- **The unsure flag is a weak warning.** On the held-out boxes it caught 3 of 16 wrong answers. Most
  wrong answers were the same in all three runs. On the development boxes no rule reached the 75%
  target on held-out folds.
- **Voting costs 3x and did not raise accuracy** (development 18 vs 19; held-out 15 vs 15). It is in
  the default for its flag.
- **The default has no fixture or shape-wall number.** Fable was run only on the real build.
- **Colour casts still mislead the material.** Examples: `andesite` → `purpur_block` and
  `cobblestone` → `pink_concrete_powder` under the shader's light. Calibration was not tested with
  Fable.
- **Pale-oak trapdoors are called `iron_trapdoor`** (held-out: 2 of 4 pale-oak trapdoor boxes; development:
  1 of 2 with Fable, both with Opus).
  Face-on open trapdoors and fences remain hard (PR #4).
- **The lookup barely works on shader lighting.** Its top-1 material is right on 3 of 27 development
  boxes even with the shape filter; the model's call 2 does most of the work.
- **`compose("oak_planks", "slab")` returns `oak_planks`, marked unsure,** because both `oak_slab` and
  `petrified_oak_slab` exist. This is a pre-existing bug, not fixed in this round.
- **The "other"-shape table has quirks:** `brown_mushroom_block` is listed as shape "other". The shape
  filter is off in the default.
- **The palette hint hurt Sonnet** (7 vs 11 of 27). It was not tested with Fable, so the app only shows
  the palette.
- **The app keeps uploaded screenshots in server memory** (the last 20). After a restart, the page
  uploads the screenshot again automatically when a box is sent.
- **Night needs calibration** (PR #4: 3-9% exact on the night wall without a click). The page shows
  the uncorrected screenshot.
- **Look-alike blocks count as wrong** in the strict score (`stripped_acacia_wood` for
  `stripped_acacia_log`).

## Open decisions

1. **Keep the vote in the default?** It gives the agreement flag, but no accuracy gain, at 3x the
   cost. `APP_VOTES=1` costs $0.038 per box with the same held-out accuracy.
2. **What should the unsure flag be?** Neither the agreement flag (19% caught on the held-out boxes)
   nor the confidence rule is reliable. The options:
   - flag everything on real builds;
   - show agreement as information only;
   - label more boxes and retune.
3. **Label other builds.** Every real-build number comes from one house.
4. **Calibration with Fable** on shaded screenshots: the colour-cast errors above are its target.
5. **Fix the `oak_slab` / `petrified_oak_slab` compose ambiguity** and the shape-table quirks.
6. **Whole-screenshot context** gained 1 box with Sonnet; it was not tried with Fable.
