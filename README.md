# Minecraft Block Identifier

You drag a box around one block in a Minecraft screenshot, and the tool names the block (for example
`tuff_brick_stairs`) with two alternatives and a note on how far to trust the answer. It is for builders who want to
know which blocks a build uses, and it learns from the corrections they make on the same build.

![Diagram of the page: a screenshot with numbered markers on the left, the selected marker's three guesses and its state on the right](docs/app-diagram.svg)

*This is a drawing of the page, not a screenshot. A real screenshot needs answers from the default model, Claude
Fable, and none were cached for my own test wall, so making one would have meant new model calls.*

## Results at a glance

| Measure | Result | Boxes |
|---|---|---|
| Exact block on the second build, which no choice had been made on | **26 of 41** (63%) | 41 |
| Answers shown as "likely right" that were right | **26 of 26** (not a fresh test, see below) | 99 |
| Labeling a few blocks of the same build: exact, with against without | **120 against 115** of 176 box runs; 51 against 42 of 56 where that block type was already labeled | 41 |

These come from two builds by one builder, 99 labeled boxes in all, so they say little about other builds, texture
packs or lighting. Details and sources: [docs/EVALUATION.md](docs/EVALUATION.md).

## How it works

1. **Upload screenshots** of one build. Each gets one brightness correction for the whole image.
2. **Drag a box** around one block.
3. **First model call:** the model sees the box enlarged and a wider view, and names the block's shape (cube, stairs,
   slab, wall, ...) and up to three materials (oak planks, tuff bricks, ...).
4. **Texture lookup, then a second model call:** a lookup without the model ranks the game's textures by color and
   pattern; the model picks the material from 13 options (the lookup's 10 and its own 3), each shown as its texture
   and its block picture.
5. **Material plus shape gives the block.** This runs three times; the majority answer is shown with two
   alternatives and one of three states. Blocks you confirm become examples for later boxes of the same build.

```mermaid
flowchart LR
  S[Screenshot] --> X[Brightness correction] --> B[Box around one block]
  B --> C1[Call 1: shape and 3 material guesses]
  B --> L[Texture lookup: 10 materials, no model]
  C1 --> C2[Call 2: material from 13 options]
  L --> C2
  C2 --> R[Material + shape = block; 3 runs, majority]
  R --> P[3 guesses and a state]
  P --> U[You confirm or correct]
  U -. examples for later boxes .-> C1
```

The app also builds a rough 3D model of the whole build from its screenshots, with a guess for every part (about
$8 to $10 per build). Its shape is the model's estimate and is not checked.

## Design decisions

The sources are from the human-AI interaction guidelines of Amershi et al. (CHI 2019) unless noted.

- **Three guesses instead of one answer.** The right block is often second or third: a builder who checks all three
  guesses is left with 10 wrong blocks of 41 instead of 15. Showing them makes correction a click (guideline 9,
  support efficient correction).
- **Three states: likely right, check this, unsure.** The model's raw confidence did not track accuracy, so the page
  shows no percentages. "Likely right" needs a high score and agreement across the three runs; it was right 26 of 26
  times, but it was built after looking at those boxes. States are told apart by outline style, not color alone
  (guideline 2, make clear how well the system can do what it can do).
- **Correction and "I had that wrong".** Picking another block, or typing any block ID, marks the answer as the
  tool's mistake, not the builder's, and the pick is kept (guidelines 9 and 15, granular feedback).
- **Labels reused within a build.** Confirmed blocks are shown to the model as examples for the rest of the same
  build. It helped on block types already confirmed (51 against 42 of 56) and slightly hurt the others (69 against 73
  of 120), so the model is told that examples are evidence, not a restriction (guideline 13, learn from user
  behavior).
- **Sharing off by default.** Corrections can be shared across your own builds, but the switch starts off: on
  another build it helped the shared block types and cost 6 of 53 boxes of the rest. Nothing leaves the computer
  except the model calls (guideline 17, global controls).

## What did not work

- **The texture lookup on shaded builds.** It ranks the right material first on 21 of 36 cells of my daylight test
  wall but on 0 of 27 boxes of a shader-lit build. There it only widens the list for the model.
- **The model's stated confidence.** No rule built from its confidences caught 75% of wrong answers without flagging
  almost everything, and answers it scored 0.25 to 0.50 were right only 18 of 45 times.
- **Run agreement as a warning.** Most wrong answers were the same in all three runs; disagreement caught 3 of 16
  wrong answers on one held-out set and 2 of 15 on the other. Three runs also did not raise accuracy over one.
- **Color calibration.** Clicking a known block to correct the colors did not help the default model on the
  shader-lit build (29 of 51 exact without it, 28 with it), so the control was removed.

## Evaluation

I labeled 99 boxes on two builds by hand. In each of two rounds I chose the settings on development boxes and then
scored the default once on boxes that had not been used for any choice. I also measured how often each state is right, whether labeling a few blocks
helps, and what a builder following simple checking rules would be left with. Every number, its source file and the
limits are in [docs/EVALUATION.md](docs/EVALUATION.md).

## Run it locally

**Prerequisites:** Python 3.11, an Anthropic API key, and four local asset folders made from Minecraft Java
Edition's assets (below). Chrome and Playwright are needed only for the browser tests, which skip without them.

**Asset folders** (not in this repository; set each with an environment variable):

| Variable | What |
|---|---|
| `BLOCK_RENDERS_DIR` | 128x128 picture of each block, `<block_id>.png` (1,213 files) |
| `BLOCK_TEXTURES_DIR` | 16x16 flat texture of each block, `<block_id>.png` |
| `FACE_TEXTURES_DIR` | every face texture, `<face>.png` (for example `oak_log_top.png`) |
| `BLOCKS_JSON` | a `blocks.json` listing each block's faces |

They come from a separate project; this repository has no script to make them. `python -m app.pin_assets` copies
them into `cache/` at a fixed version so that cached answers stay valid.

**Environment variables:** copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY`. Optional settings, with their
defaults: `APP_MODEL=claude-fable-5-2`, `APP_EFFORT=medium`, `APP_VOTES=3` (runs per box), `APP_MEMORY=1` (use
confirmed blocks as examples), `APP_CEILING_USD=15` (the app stops making calls at this spend), `APP_DEMO=0`.

```bash
python3.11 -m pip install -r requirements.txt
cp .env.example .env                              # then add your API key
python3.11 -m pytest -q                           # no model calls
python3.11 -m uvicorn app.main:app --port 8000
# http://127.0.0.1:8000          the identifier
# http://127.0.0.1:8000/score    label boxes on a screenshot for testing (no model calls)
# http://127.0.0.1:8000/fixture  label the cells of a shape test wall
# http://127.0.0.1:8000/evals    the evaluation charts (no model calls)
```

**Demo mode:** with `APP_DEMO=1`, a box drawn near the next step of `samples/demo_script.json` (git-ignored; you write
your own) snaps to it and is answered from the disk cache. `python -m app.demo_warm` fills the cache for the script
first.

**Cost:** about $0.11 per box with the default (three runs), about $0.14 once confirmed blocks are used as examples,
and $8 to $10 for a 3D model. Answers are cached on disk, so asking again costs nothing.

## What is not in this repository, and why

- **Minecraft textures and block pictures.** They belong to Mojang. The app reads them from local folders at run time.
- **Screenshots of the example builds.** The builds and screenshots belong to their builder. They, my labels, saved
  projects and the model cache stay in the git-ignored `samples/` and `cache/` folders.

## Credits

- Example builds and screenshots: WBuilds.
- Not affiliated with Mojang or Microsoft. Minecraft is a trademark of Mojang.
- Built with Claude and Claude Code; the app calls Claude Fable. I set the goals, the evaluation rules and the
  decisions, labeled every test box and built the test wall; Claude Code wrote the code, ran the evaluations and
  drafted the documents for my review.
- three.js (MIT license) is included in `app/static/vendor/three/`.

## Course context

Final project for Drexel University INFO 693, Human-AI Interaction, Fall 2026.
