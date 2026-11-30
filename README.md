# Minecraft Block Identifier

Class project demo. Upload a Minecraft screenshot, click a region, and see the
model's top 3 block guesses with a confidence and a reference picture for each.
A toggle highlights regions the model is unsure about. A separate eval script
measures accuracy against hand-labelled ground truth.

Model: Claude Haiku (`claude-haiku-5-5`, set in `app/config.py`).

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
python3.11 -m pytest -q       # asset loader test (counts 1,213 block IDs)
python3.11 -m uvicorn app.main:app --port 8000
# open http://127.0.0.1:8000
```

Eval:

```bash
python3.11 -m eval.run
```

Every model response is cached in `cache/` (git-ignored), so reruns are free.
Running spend is tracked in `cache/spend.json`.

## Measured eval results

From one real run of `python -m eval.run` on 2026-11-30 (full table and the 20 most
common confusions per condition are in [eval/RESULTS.md](eval/RESULTS.md); raw
per-tile output in `eval/results.json`). 192 tiles from the two sanctioned
ground-truth fixtures, model `claude-haiku-5-5`, unsure threshold 0.6.

| Condition | Top-1 strict | Top-1 look-identical | Top-3 strict | Top-3 look-identical | Wrong answers flagged unsure (strict) | Flags on right answers (strict) | Cost |
|---|---|---|---|---|---|---|---|
| A. no reference pictures | 18.2% | 19.8% | 36.5% | 38.5% | 78.3% | 12.1% | $0.0375 |
| B. flat 16x16 textures | 27.1% | 29.2% | 41.1% | 43.8% | 82.1% | 18.4% | $0.0454 |
| C. 128x128 block pictures | **28.1%** | 29.2% | 41.7% | 44.3% | 79.7% | 24.1% | $0.0453 |

Shared step-1 tile calls cost $0.0436. Whole eval: about $0.17.

**Condition C (128x128 block pictures) had the best strict top-1, so the app uses
it by default** (`REFERENCE_MODE=render`; override with `none` or `texture`).
C beat B by 1 percentage point, which is 2 tiles out of 192, so B and C are
effectively tied on this data.

### Unsure flag

The app flags an identification as unsure when the top confidence is below
**0.55** (`UNSURE_THRESHOLD`), or the best texture-lookup distance is above
**267.35** (`LOOKUP_DISTANCE_THRESHOLD`), or the lookup's top match and the
model's top match have different flat textures. Both thresholds were tuned on
fixture 01 only; fixture 02 numbers are in [eval/RESULTS.md](eval/RESULTS.md).
The lookup-only method (D) uses a distance threshold of **104.06**
(`LOOKUP_DISTANCE_THRESHOLD_D`).

Accuracy is low. On these tiles, step 1 listed the true block among its candidates
for 85 of 192 tiles, and the step-2 option set (candidates plus look-alikes) held it
for 91 of 192, so step 2 usually never sees the right answer as an option.
