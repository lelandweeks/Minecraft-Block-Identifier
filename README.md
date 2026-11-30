# Minecraft Block Identifier

Class project demo. Upload a Minecraft screenshot, then click a block (or drag a
box around one) to see the top 3 block guesses with a confidence, a reference
picture, a one-sentence reason and an unsure flag for that spot. A separate eval
measures accuracy against hand-labelled ground truth.

Model: Claude Haiku (`claude-haiku-5-5`, set in `app/config.py`).

## How it identifies a spot (method E)

1. **Texture lookup, no API call** (`app/lookup.py`). The crop is resized to
   16x16 with area averaging and compared with the flat texture of every one of
   the 1,213 valid blocks by mean Lab colour plus a Lab colour histogram, after
   brightening the crop to the texture's mean brightness (in-game faces are
   darker than the flat texture). Texture features are cached in
   `cache/texture_features.npz`.
2. **Claude Haiku's own top 3 guesses** from a step-1-style call on the crop.
3. **Claude Haiku chooses** from lookup top 10 + its own top 3 (de-duplicated,
   at most 12), each shown with its 128x128 block picture.

The app uses **condition E** because it had the better strict top-1 on the
held-out fixture 02: **53.1% vs 36.5%** for the lookup alone (D). Set
`APP_METHOD=D` to run the lookup alone with no API calls.

## Assets are not in this repo

This repository is public. Mojang textures, block pictures, screenshots and
eval crops are **never committed**. They are read at runtime from local folders
configured in `app/config.py`, each overridable with an environment variable:

| What | Env var |
|---|---|
| 128x128 block pictures (`<id>.png`, 1,213 files) | `BLOCK_RENDERS_DIR` |
| 16x16 flat textures (`<id>.png`) | `BLOCK_TEXTURES_DIR` |
| Eval ground-truth fixtures | `GROUNDTRUTH_DIR` |

The app fails with a clear message if a folder is missing.

## Run steps

```bash
python3.11 -m pip install -r requirements.txt
cp .env.example .env          # then put your real ANTHROPIC_API_KEY in .env
python3.11 -m pytest -q       # asset loader, lookup, candidate set, unsure rule (no API calls)
python3.11 -m uvicorn app.main:app --port 8000
# open http://127.0.0.1:8000
```

Using the app:

- **Click** a block: the app identifies a square around the point. The
  **Click size** slider sets its side in screenshot pixels (default 64,
  `CLICK_CROP_PX`).
- **Drag** a box to identify exactly that area.
- Every identified spot stays as a **marker**. Its label stays hidden until you
  click the marker; the side panel shows the top 3, confidence, reference
  pictures, the reason and whether it is unsure.
- **Show unsure blocks** highlights unsure markers; the **Inventory** counts
  markers per top-1 block.
- **Suggest regions** runs the automatic region finder over the whole
  screenshot (one call to find boxes, then each box is identified). It no
  longer runs on upload.

A click costs about $0.0005 with method E: two small Haiku calls, which
averaged $0.00023 each in the eval (step-1-style call $0.0436 / 192 tiles,
step 2 $0.0451 / 192 tiles). Method D makes no API calls.

Eval (in this order; every model response is cached in `cache/`, so reruns are free):

```bash
python3.11 -m eval.run               # first run: conditions A, B, C -> eval/results.json
python3.11 -m eval.lookup_eval       # lookup recall per distance function -> eval/LOOKUP.md (no API calls)
python3.11 -m eval.candidate_recall  # step-2 candidate recall -> eval/CANDIDATES.md (no API calls)
python3.11 -m eval.run_de            # conditions D, E + unsure-flag tuning -> eval/RESULTS.md
```

`eval.run` also rewrites `eval/RESULTS.md` with A–C only, so run `eval.run_de`
after it. Running spend is tracked in `cache/spend.json`, with an $8 hard stop.

## Measured eval results

192 tiles (one block face each) from the two sanctioned ground-truth fixtures,
96 per fixture. A, B and C are the first run, read from `eval/results.json`
and not rerun; D and E are from `python -m eval.run_de` on 2026-11-30. The
texture lookup that D and E use was **tuned on fixture 01 only**, so the
fixture 02 column is the fair comparison. "LI" counts look-identical blocks
(`infested_X`=`X`, `waxed_X`=`X`, `petrified_oak_slab`=`oak_slab`) as correct.
Candidate recall = the true block was among the options the model chose from.

| Condition | Top-1 strict | Top-1 LI | Top-3 strict | Top-3 LI | Candidate recall (strict) | Fixture 02 top-1 strict | Cost (192 tiles) |
|---|---|---|---|---|---|---|---|
| A. no reference pictures | 18.2% | 19.8% | 36.5% | 38.5% | 47.4% | 15.6% | $0.0375 |
| B. flat 16x16 textures | 27.1% | 29.2% | 41.1% | 43.8% | 47.4% | 25.0% | $0.0454 |
| C. 128x128 block pictures | 28.1% | 29.2% | 41.7% | 44.3% | 47.4% | 30.2% | $0.0453 |
| D. texture lookup only, no model | 32.8% | 32.8% | 55.2% | 56.2% | — | 36.5% | $0 |
| **E. lookup top 10 + Haiku top 3, Haiku chooses with 128x128 pictures** | **49.0%** | **50.5%** | **71.4%** | **74.0%** | **81.2%** | **53.1%** | $0.0451 |

Unsure-flag columns, per-fixture numbers and the 20 most common confusions for
E are in [eval/RESULTS.md](eval/RESULTS.md).

### Texture lookup recall per distance function

Strict recall (true block in the top k) on fixture 01, best setting of each
function tuned on fixture 01. Full table, look-identical numbers and the
literal variants are in [eval/LOOKUP.md](eval/LOOKUP.md).

| Distance function | @1 | @5 | @12 |
|---|---|---|---|
| (a) per-pixel Lab, mean brightness matched | 14.6% | 34.4% | 53.1% |
| (b) mean Lab + Lab histogram (**chosen**) | 29.2% | 61.5% | 72.9% |
| (c) blend of (a) and (b) | 31.2% | 62.5% | 71.9% |

The chosen function (b) on held-out fixture 02: **36.5% @1, 72.9% @5, 85.4% @12**.
The new step-2 candidate set holds the true block for 156/192 tiles (81.2%; 83/96
on fixture 02), up from 91/192 with the first run's set ([eval/CANDIDATES.md](eval/CANDIDATES.md)).

### Unsure flag

The app flags an identification as unsure when the top confidence is below
**0.55** (`UNSURE_THRESHOLD`), or the best texture-lookup distance is above
**267.35** (`LOOKUP_DISTANCE_THRESHOLD`), or the lookup's top match and the
model's top match have different flat textures. Both thresholds were tuned on
fixture 01 only. The lookup-only method (D) uses a distance threshold of
**104.06** (`LOOKUP_DISTANCE_THRESHOLD_D`).

On fixture 02 the flag catches all 45 wrong answers (the first run's rule:
80%), but it flags 79 of 96 tiles, and 43% of flags land on right answers.
Almost all of its signal comes from lookup/model disagreement; the distance
signal alone fires on 7 tiles.

## Known limits

- **Two fixtures only.** Both are flat walls of blocks seen head-on in one
  lighting setup. No accuracy number exists for other screenshots, angles,
  lighting, shaders or texture packs. One run, no variance estimate.
- **The lookup was tuned on fixture 01**, and its grid was widened three times
  during development while fixture 02 recall was being printed (selection
  always used fixture 01 only).
- **One face per block.** The lookup compares against one flat texture per
  block, so it cannot tell stairs, slabs or walls from their base block, and a
  block whose sides differ (logs, furnaces, observers) only matches its stored
  face.
- **Non-cube blocks rank too.** The lookup ranks every texture, so doors,
  trapdoors, rails and plants can outrank full blocks (see D's confusions).
- **The unsure flag is noisy:** it flags most identifications (above).
- **Suggest regions is coarse.** On mixed walls the region finder draws boxes
  around whole rows rather than single block types, so most suggested regions
  come back unsure. It is unchanged from the first version except for the
  identification step.
- **Click size is fixed per click.** A square larger than one block face mixes
  several blocks.
- Only `redstone_wire` needed a tint. The grass, leaves and vine textures in
  the asset folder are already coloured green, so other biome colours are not
  modelled.
