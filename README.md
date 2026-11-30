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
