# Minecraft Block Identifier

Class project demo. Upload Minecraft screenshots of one build, drag a box around a block, and get the block
as **material + shape** (for example `tuff_bricks` + `stairs` = `tuff_brick_stairs`): the 3 most likely
blocks with pictures, the reasons, and one of three states: likely right, check this, unsure. Blocks you confirm or correct become examples
for the rest of the build ([Project memory](#project-memory)). A separate eval measures accuracy
against hand-labelled ground truth; `/evals` shows every result.

Default: method **F** with **Claude Fable** (`claude-fable-5-2`), effort `medium`, **3 runs per box**,
majority answer, **memory on**. Every piece is a setting ([Settings](#settings)); no code edits needed.

## Presentation page (`/talk`)

Ten full-window slides for the 15-minute video: a three.js scene per slide (the vendored three.js) with HTML text
over it. No model calls.

- **Text and numbers:** all in [app/static/talk.json](app/static/talk.json) (slide text, bar values, block IDs,
  speaker notes, time per slide). Edit it and reload. Bars are drawn from the numbers written there
  ("5 of 27"); state outlines use the app's marker styles.
- **Keys:** right / left arrow = next / previous step, then slide (PageDown / PageUp and Space also work); Home;
  End; F = full screen; H = hide the slide number; B = backdrop off / on. `/talk#6` opens slide 6. `/talk?fps`
  shows the frame rate next to the slide number.
- **Backdrop** ([app/static/talk_backdrop.js](app/static/talk_backdrop.js)): a dusk landscape drawn in code, not
  copied from any picture, as one horizon band per slide. The band starts 40 px below the lowest text, chart, bar,
  label or 3D scene of the slide (all steps shown) and runs to the bottom edge across the full width; one
  full-width fade covers its first 120 px. Nothing of the backdrop is drawn above it except the clouds. Inside the
  band: a sky gradient (deep purple to a thin pink-orange band) and 4 layers of stair-stepped mountains (16 px
  steps), scaled into the band, drifting sideways and shifting with the camera move between slides; and a terrain
  strip of real block textures at 48 px per block (grass, dirt, stone, a cherry tree, flowers, 2 torches with a
  glow) in one merged mesh, where a column or the tree that would reach above the band sinks below the edge. A band
  under 90 px shows only a thin horizon glow along the bottom edge. Each slide sets `"backdrop"` in talk.json:
  `full` (slides 1, 5, 10; the only ones with clouds, and only clouds with no content within 80 px), `light`
  (2, 3, 4, 9: mountains at half opacity, terrain only in the outer corners), `minimal` (6, 7, 8: the gradient and
  the farthest mountains only). A missing texture is drawn in a flat color.
- **The original build beside the model (slides 1 and 10):** the real Crimson Hearth front screenshot in a thin
  light frame, the same height as the 3D model (smaller on slide 10), labeled "The original build, by WBuilds" and
  "What the tool built from 7 screenshots", with "The roof block is wrong." under the model. The screenshot is the
  builder's work and is never committed: talk.json names its path (`"original": {"image": ...}` in the model
  scene, under `samples/` or the projects folder) and `/api/talk/original/<slide>` reads it at runtime. Without
  the file the model shows alone with its caption, as before. The model rests facing front for 3 seconds on each
  turn (`"pause"`), starting there when the slide opens.
- **Background color:** `"background"` in talk.json (now `#2b2150`, a deep purple). The page, the 3D scene, the fade
  over the landscape and the slide-number pill use it; the empty part of bars and block rows (a darker purple), the
  clouds and the purples of the sky and mountains are derived from it (`palette()` in talk_backdrop.js).
- **Speaker notes:** `/talk/notes`, plain text for printing.
- **Nothing is committed for it:** block textures come from `/api/textures/<id>.png` and the Crimson Hearth model
  from `samples/model3d/crimson/model.json` (`/api/talk/model/crimson`) at runtime. When one is missing, the
  block is drawn in a plain color and the slide still works.
- **Screenshots and checks:** `python3.11 -m tests.talk_shots` saves every slide at 1920x1080 and 1280x720 to
  `samples/talk/` (git-ignored) and fails if any text leaves its slide, is cut off or overlaps; if any text is
  under 7:1 against what is behind it; if the backdrop changes what is behind text by more than 1.15:1; if any
  backdrop pixel shows where the slide draws something; if any backdrop pixel but a cloud is above the band, or
  the band starts less than 40 px under the lowest content; or if the terrain leaves the band. It prints the
  lowest text contrast and, per slide, the band's height or "thin glow".
- Every number on the slides was checked against the result files in `eval/` when the page was made.

## Corrections that improve later answers (PR #12)

Both builds were used before this PR (Crimson Hearth in PRs #5-#11, the cherry blossom house in PRs #9-#11);
every number below is on boxes already seen, one run per box.

- **Save and reopen works.** Opening any saved project with an identified marker used to fail ("Open failed:
  Cannot read properties of undefined"). Fixed; a browser test corrects a marker and a 3D part on a copy of
  `samples/projects/cherry_house`, saves, reloads, opens, and checks that both corrections, the model, the
  states, the "to check" count and the inventory come back (`tests/test_save_reopen.py`).
- **Re-check with my corrections.** A button "Re-check with my corrections (N boxes, about $X)" re-runs every
  marker and every 3D part you have not confirmed, with the project's confirmed blocks as examples (a pick on a 3D
  part counts). It shows the runs and the cost and asks first; markers get the app's 3 runs, parts 1 run like the
  3D build; the cost uses the measured price of one memory run ($0.0445, `eval/results_learning.json`). A confirmed
  block is never changed. Afterwards **Changed after your corrections** lists old → new per marker and part, and
  each keeps its old answer under **Before the re-check** (saved with the project). On cherry_house, one part
  correction (upper walls → `cherry_planks`) changed the first guess of 41 of the 79 other parts; whether those
  changes are right was not scored (the parts have no labels of their own).
- **Similarity gate** ([eval/GATE.md](eval/GATE.md)): a confirmed crop is shown as an example only when its colour
  distance to the new box is at most **23.2** (the distance already used to pick examples). Chosen on Crimson Hearth
  only (k = 10): the candidates 15.8 and 23.2 both got 36 of 48, as did no gate; the rule set beforehand took the
  larger. On the cherry blossom house (k = 10): **23 of 31 with the gate, 21 of 31 without**; not yet confirmed 14 vs
  12 of 21, already confirmed 9 vs 9 of 10. Kept (rule: the new-block group must not get worse, the confirmed group
  may drop at most 1 box). Two boxes of 31 is within what a second run could change.
- **Corrections library across builds** (off by default, nothing leaves the machine). With **Share my corrections
  across my builds** on, **Save project** puts the project's confirmed blocks in `samples/library/` (block ID, the
  crop, the source project); other projects then get them as examples after their own confirmed blocks, under the
  same gate, marked "Confirmed by the builder in another build". The panel lists entries per block type with
  Delete per entry and Delete all.
- **Cross-build eval** ([eval/CROSSBUILD.md](eval/CROSSBUILD.md)): each build's labels as the library for the other
  build's boxes, memory from the library only. **Two builds by one builder with similar lighting.**

  | Boxes | Block type | Boxes | Exact, no memory | Exact, library | Material, no memory / library | Shape, no memory / library |
  |---|---|---|---|---|---|---|
  | Cherry blossom house (Crimson Hearth library) | in the library | 11 | 7 | 8 | 7 / 10 | 8 / 9 |
  | | not in the library | 30 | 20 | 20 | 22 / 22 | 23 / 20 |
  | Crimson Hearth (cherry blossom house library) | in the library | 5 | 3 | 5 | 3 / 5 | 4 / 5 |
  | | not in the library | 53 | **31** | **25** | 32 / 28 | 40 / 39 |

  It helped block types already in the library (10 of 16 → 13 of 16) and, on Crimson Hearth, hurt the others
  (31 → 25 of 53). The switch stays off by default and says so.
- **Clicks no longer identify.** A single click shows "Drag a box around one block."; the fixed click square is
  gone from the page.
- **The block pictures are pinned.** At 12:15 on 2026-12-05 the separate `blocks` repo merged a commit that
  re-rendered 61 block pictures, `oak_door` among them, which is a shape example in every first call. From then on
  no cached answer matched: evals, demo mode and the app replay would all have run live. `python -m app.pin_assets`
  copies the pictures and textures as of the commit before (read from that repo's git history; its working tree
  is not touched) into `cache/assets_pinned/` (git-ignored), and the app uses that copy when it is there.
- **Demo mode** has a re-check step for cherry_house (below, [Project memory](#project-memory)).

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

**The app's real default, memory on and 3 runs** (PR #10, measured once): second build, k = 10,
ordering 1: **21 of 31 exact**, the same as one run with memory on those boxes (21 of 31; the same 21
boxes right); 3 runs without memory got 19 of 31. The two extra runs added cost and no accuracy here
(`eval/run_memory_votes.py`, `eval/results_memory_votes.json`).

## The three states (PR #10)

Each identified marker shows one state (`app/states.py`; the page uses the same rule):

- **Likely right**: the top block's score (material score x shape score, means over the 3 runs) is
  0.75 or higher and the 3 runs agree.
- **Unsure**: the runs disagree, or the box is too dark.
- **Check this**: everything else.

From the stored runs of the default (memory off, 3 runs; no new calls, `python -m eval.run_evals6`):

| State | Second build (41 boxes) | Crimson Hearth (58 boxes) |
|---|---|---|
| Likely right | **10 right of 10** | **16 right of 16** |
| Check this | 13 right of 26 | 14 right of 30 |
| Unsure | 3 right of 5 | 3 right of 12 |

The 0.75 band was fixed in PR #9 before its runs were looked at. The states were built afterwards, on
these same 99 boxes, after seeing that band right on 26 of 26. So the table describes these runs; it is
not a fresh test, and a third build would be the first real one. On the memory-on run above, 8 of the
31 boxes were Likely right (8 right), 23 Check this (13 right) and none Unsure.

## 3D model of the build (PR #11)

The **3D model** tab, beside the screenshots, turns a project's screenshots into a rotatable block model
in which every part already has a block guess, hidden until you click it. **Build model** runs it and shows
progress per step. The view carries the caption: *This model is the AI's estimate of the build's shape.
Unknown parts are not guessed.*

**How the model is made** (`app/model3d/`, Claude Fable):
1. One call per screenshot: which side of the build it shows, the camera's height, the rough size in
   blocks of what is visible, and notable features.
2. One call with every screenshot and those answers returns the **build spec**: at most 80 parts. Each
   part is one shape on a block grid (filled or hollow box, single block, run of stairs, slab layer,
   fence or wall posts, thin panels, gable or shed roof run). It has a name, a block ID, and evidence
   boxes saying where each screenshot shows it. The server checks the spec against a strict schema and
   expands it to blocks; later parts overwrite earlier ones.
3. Up to two critique rounds. The spec is drawn from each screenshot's side with a flat-colour software
   renderer and sent beside its screenshot. The model rates the current spec and corrects it, a last call
   rates the final round, and the round the model rated highest is kept.
4. For every part with evidence, the existing identifier (app settings, memory on, **one run**) runs on
   the part's best evidence box.

**What is estimated:** everything about the shape. Sizes and positions are counted by the model from the
screenshots; there is no camera solving or photogrammetry. Nothing checks the geometry.

**What is unknown:** a part no screenshot shows. It is drawn as a hatched grey block and never guessed.
In the two builds the model gave evidence to every part, so none is unknown; nothing checks that each
evidence box really shows its part.

**Each part has two guesses:** the identifier's top 3 from the close-up, and the block the reconstruction
call named while looking at the whole build. The panel shows the top 3. If the whole-build block is not
among them, it is added as a fourth option labelled *from the whole-build view*. The model is coloured
(with real textures, from the local asset folder at runtime) by the first option.

**Part states.** This rule was chosen on boxes already used: both builds' labels were used in PRs #5-#10.
When the two guesses agree (same block ID), the labels inside those parts were right 9 of 12 times on the
cherry blossom house and 4 of 5 on Crimson Hearth. That is under the 85% bar set beforehand on both
builds, so **agreement did not help** and no part is "likely right". A part whose two guesses name
different materials is **unsure**; every other part with evidence is **check this**. With one run per
part, the app's own rule could not give "likely right" either.

| Parts | Likely right | Check this | Unsure | Unknown |
|---|---|---|---|---|
| Cherry blossom house | 0 | 31 | 49 | 0 |
| Crimson Hearth | 0 | 9 | 71 | 0 |

**Picking a block** on a part applies to the whole part. It becomes a confirmed block of the project
(project memory), and the page offers to review the other parts whose first guess was the same block.
A part over 40 blocks carries the line *This part may contain more than one block.*

**The inventory** can count from the markers or from the 3D model. From the model it counts blocks
per type, with unknown blocks in their own row at the top.

**Label check** (block labels only; nothing checks the geometry; `eval/MODEL3D.md`). A labelled box matches
the part whose evidence box on the same screenshot contains its centre (the smallest such box wins):

| | Cherry blossom house | Crimson Hearth |
|---|---|---|
| Labels that matched a part | 37 of 41 | 43 of 58 |
| Exact / same material / same shape | 11 / 12 / 24 | 14 / 15 / 20 |
| The whole-build view's block, exact | 17 | 7 |

**Crimson Hearth's screenshots:** its model was built from its 7 screenshots plus `IMG_0628`, which was
**sent by mistake**: it is a phone screenshot of a status page, not the build. No part rests on it, and
the viewer leaves it out.

**Cost:** building a model costs about $8-$10 (measured: $8.49 for the cherry blossom house; $9.94 for
Crimson Hearth, of which about $2.74 was a critique call that ran out of output tokens). The page shows the projected cost and asks first;
building again with the same screenshots in the same order replays from the disk cache for free.
**Demo mode** (`APP_DEMO=1`) replays the saved models of both houses from `samples/model3d/` with no model
call when the project holds their screenshots.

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

## What the PR #5 numbers mean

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

## Project memory

A **project** is one build: several screenshots, the markers on each, and the blocks the builder
confirmed. Picking a block for a marker (the first guess, another guess, or a typed ID) makes it a
**confirmed block**: its block ID, its crop and the screenshot it came from.

**How the model uses it** (`app/memory.py`, setting `APP_MEMORY`, on by default):
- For each new box, up to **6 confirmed blocks** are chosen, nearest the box by colour (mean Lab colour
  and brightness spread of the block's pixels), **at most 2 per block ID**.
- Both model calls see them after the box's own images: each crop with its block ID, "Confirmed by the
  builder in this build", under a heading that says they are **evidence, not a restriction: the boxed
  block may be a block that is not confirmed yet**.
- The confirmed blocks' materials are added to the material options (nearest first, at most 6 added).
- With **no confirmed blocks the requests are byte-identical** to the pipeline without memory, so cached
  answers still apply. This is tested (`tests/test_memory.py`) and held on real data: the 58
  development boxes at k = 0 came 58 of 58 from the cache.
- The crops are cut on the server from its copy of the screenshot, with that screenshot's lighting
  correction. If the server no longer has it, the page's own crop is used.
- Details shows which confirmed blocks were shown and the **no-model baseline**: the block of the
  confirmed crop nearest by colour.
- The example count (6) and wording (A) were fixed on the development boxes, then frozen
  ([eval/LEARNING.md](eval/LEARNING.md)).
- **Similarity gate** (PR #12, `GATE_DISTANCE` = 23.2): a confirmed block farther than that in colour is not shown
  and its material is not added; with none close enough the request is the plain one ([eval/GATE.md](eval/GATE.md)).
- A pick on a **3D model part** is a confirmed block too (its evidence box).
- **Re-check with my corrections** runs the unconfirmed markers and parts again with them (PR #12, above).

**Correction carry-over.** After a correction X → Y, if other markers in the project still have X as
their top guess, the panel offers: "You changed X to Y. N other markers say X. Review them?" Review steps
through them (Previous / Next / Done). Nothing is changed automatically.

**What is stored, and where:**

| What | Where | When |
|---|---|---|
| The project (screenshots, markers, results, confirmed blocks with crops) | the open page only | always; gone on reload unless saved |
| The same, on disk | `samples/projects/<name>/project.json` + the screenshots | only when you click **Save project**; **Open project** loads it |
| Corrections library: each confirmed block's ID, crop and source project | `samples/library/` | only on **Save project** while **Share my corrections across my builds** is on (off by default); delete per entry or all in the panel |
| Uploaded screenshots | server memory (last 20) | while the server runs |
| Model answers | `cache/responses/` | every model call (as before) |

`samples/` and `cache/` are git-ignored, so none of this can be committed. Nothing leaves the
machine except the model calls themselves.

**Several screenshots.** **Add screenshot** adds one to the project; the thumbnail strip under the
screenshot switches between them (number and marker count on each). Markers stay with their screenshot.
The inventory, the "to check" count, the memory and the carry-over prompt cover the whole project.
**Copy list** and **Download CSV** export the inventory, headed "Estimate", with the confirmed count and
the count in each state.

**Demo mode** (`APP_DEMO=1`). `samples/demo_script.json` (git-ignored) is an ordered list of steps:
screenshot, box, optional correction (the block the presenter picks).
- `python -m app.demo_warm` runs the script through the app's own request, so every step is in the disk
  cache. Each step gets the corrections of earlier steps as memory.
- In the page, a box that overlaps the next scripted box (30% of the smaller box) on the same screenshot
  snaps to it and answers at once. A "demo mode" tag shows in the top bar. Any other box runs live.
- A starter script for Crimson Hearth is in place. Its steps: the door (Likely right); the front step
  (Unsure: it comes before any correction, so it is still flagged); a shutter the model calls
  `iron_trapdoor` (pick `pale_oak_trapdoor`); a second shutter, which the memory then gets right
  (Check this, tagged "matches a block you confirmed"); a roof stair (Check this).
- If the presenter confirms blocks the script does not list, later steps no longer match the cache and
  run live.
- **Re-check step** (PR #12): the script's `"recheck"` entry names a saved project and the picks to make
  (`{"project": "cherry_house", "part_corrections": [{"part": 2, "block_id": "cherry_planks"}]}`).
  `python -m app.demo_warm --recheck` sends every request the page will send. Open project cherry_house, go to
  the 3D model tab, click the pink upper wall, pick `cherry_planks`, then click **Re-check with my corrections**:
  all 79 parts answer from the cache (checked through the page at 1280 and 730 px wide: 158 of 158 requests from
  the cache, $0). The confirm box still shows the live cost; in demo mode it adds that the answers are cached.
  Keep the sharing switch off for this step (the library would change the requests).

## Evals (PR #9)

No new model calls except the learning curve (item 5) and the held-out run (item 7). Development = the
58 Crimson Hearth boxes; held-out = the 41 boxes of the second build. `/evals` draws all of it.

**Learning curve on the development boxes** (one ordering; 6 examples, wording A):

| k | Boxes | Exact, memory on | Exact, memory off (same boxes) | Already confirmed: on / off | Not yet confirmed: on / off | No-model baseline |
|---|---|---|---|---|---|---|
| 10 | 48 | **36** (75.0%) | 29 (60.4%) | 10 / 3 of 10 | 26 / 26 of 38 | 5 |
| 20 | 38 | **27** (71.1%) | 23 (60.5%) | 8 / 3 of 11 | 19 / 20 of 27 | 3 |

Choosing the example count and wording (most exact over k = 10 and 20; a tie goes to fewer examples,
then wording A): 6 examples with wording A got 63, 6 with wording B 63, and 3 with wording A 62. The
differences are within noise.

**6a Builder simulation** (default, wrong blocks left; a check fixes a box only if the true block is
among the three guesses shown):

| Builder rule | Development (58) | Held-out (41) |
|---|---|---|
| Accepts every first guess | 25 | 15 |
| Checks only flagged boxes | 22 (12 flagged) | 13 (5 flagged) |
| Checks all three guesses on every box | 17 | 10 |

**6b Family and version.** Most misses are in a few families. Development: `pale_oak_planks` family
5 of 12, `polished_tuff` 2 of 6, `andesite` 2 of 5. Held-out: `cherry_planks` 8 of 10, `spruce_planks`
4 of 7, `stone_bricks` 4 of 7. **By version: not usable.** `block-versions.json` starts at its oldest
ingested version (26.1.2) and gives that version to every older block. All 58 development boxes and all
41 held-out boxes are in that one bucket, so accuracy by version shows nothing. Tables:
[eval/EVALS6.md](eval/EVALS6.md).

**6c Look-alike family flag** (flag an answer whose material is in a family with known look-alikes):

| Flag | Development: flagged | caught | Held-out: flagged | caught |
|---|---|---|---|---|
| Run disagreement (the app's flag) | 12 of 58 | 9 of 25 | 5 of 41 | 2 of 15 |
| Given families (pale oak, birch, quartz, iron; tuff, stone brick, andesite, cobblestone) | 26 | 12 | 8 | 2 |
| Given families OR run disagreement | 30 | 16 | 11 | 4 |
| Given + same visible texture | 30 | 13 | 14 | 4 |
| Given + same visible texture OR run disagreement | 33 | 16 | 16 | 6 |
| Given + same visible texture + development confusions | 43 | 24 (in-sample) | 20 | 6 |
| All three OR run disagreement | 43 | 24 (in-sample) | 22 | 8 |

On the held-out build no flag caught more than about half the wrong answers without flagging over half
the boxes. The development-confusion families were built from the development boxes, so their
development row says nothing.

**6d The model's own score against accuracy** (top block's score = material x shape, means over the 3
runs; 4 equal bands, fixed before looking):

| Score | Development: right | Held-out: right |
|---|---|---|
| 0.00-0.25 | 1 of 6 | 0 of 1 |
| 0.25-0.50 | 9 of 24 | 9 of 21 |
| 0.50-0.75 | 7 of 12 | 7 of 9 |
| 0.75-1.00 | **16 of 16** | **10 of 10** |

Every box scored 0.75 or more was right on both builds (26 of 26). Since PR #10 the page uses this band
for its **Likely right** state ([The three states](#the-three-states-pr-10)); the raw score is still only
in Details.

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
2. **You draw a box** around one block or one visible face. A single click identifies nothing; it shows
   "Drag a box around one block." (PR #12: the fixed click square was removed.)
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
9. **State:** unsure when the 3 runs do not all agree on both material and shape (or the box is too
   dark); likely right when they agree and the top block's score is 0.75 or more; check this otherwise.
   With `APP_VOTES=1`, unsure uses the rule tuned on the 27 boxes instead (shape confidence < 0.55 or
   top-two material gap < 0.15), and no box can be likely right.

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

**Pinned copy** (PR #12): when `cache/assets_pinned/` exists (made by `python -m app.pin_assets` from the
`blocks` repo's git history at a fixed commit), the first three folders are read from it, so the requests and the
disk cache do not change when the `blocks` repo moves on. The env vars still override it.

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
# open http://127.0.0.1:8000/evals    every eval result, with charts (no model calls)
# open http://127.0.0.1:8000/talk     the presentation (no model calls); /talk/notes = speaker notes to print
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
| `APP_MEMORY` | `1` | show the model the project's confirmed blocks ([Project memory](#project-memory)) |
| `APP_DEMO` | `0` | demo mode: boxes near the next step of `samples/demo_script.json` snap to it |
| `APP_LEDGER`, `APP_CEILING_USD` | `cache/app_spend.json`, `15` | the app's own spend ledger and cap |
| `SPEND_LEDGER`, `SPEND_CEILING_USD` | `cache/spend_key2.json`, `40.0265` | the evals' ledger and cap (PR #9: $30 on top of $10.0265) |
| `HAIKU_` / `SONNET_` / `OPUS_` / `FABLE_CEILING_USD` | unset | optional per-model caps (evals) |

The app checks its spend against the cap on every call, but the page shows nothing about it until the
cap is reached. Then every model call is refused, the line under the top bar shows "Spend cap reached"
at its right end (hover it for the amount and how to raise the cap) and the result panel says so.

Using the app (the page fits one window from 700px wide; only the result panel scrolls; reference
shots `samples/ui_730.png`, `samples/ui_1280.png`, git-ignored):
- The line under the top bar gives the scope: Minecraft Java Edition with default textures; answers are
  estimates. Until a marker is selected the panel also says how often the first guess was right in
  testing (a little over half the time on two real builds: 15 of 31 and 26 of 41 held-out boxes).
- **Drag a box** around one block. A single click uses a fixed square and is less accurate; the
  panel says so until the first marker exists. The marker shows a spinner and the panel says
  "Identifying…"; a voted box takes several seconds.
- Every identified spot stays as a numbered marker. The panel shows the selected spot: its crop,
  whether the runs agree (for example "3 of 3 runs agree"), and the 3 most likely blocks in words:
  the first guess plain, the other two "also possible". No percentages. A collapsed **Details**
  section has the raw numbers, labelled "model's own score (not checked against accuracy)", the
  shape and both reasons.
- **States** ([The three states](#the-three-states-pr-10)), told apart by the marker's outline, not
  colour alone: **Likely right** solid blue; **Check this** dashed amber; **Unsure** double orange line
  with "?" on its number; confirmed solid green with ✓. A key sits under the marker list. Unsure
  happens when the 3 runs disagreed, or when the box is too dark (its block pixels average below
  `DARK_LUMA` = 21 after correction, `app/light.py`), even if the runs agree; the panel says which:
  "the 3 runs disagreed" or "too dark: try a daytime screenshot". The top bar always shows
  **"N to check"**: Check this + Unsure over the whole project, not counting confirmed markers.
  **Show states** (on by default) draws the outlines. The selected marker gets a green ring outside
  its outline.
- **"matches a block you confirmed"**: a small tag in the panel when the top answer is a block type
  you already confirmed on another marker of the project.
- **Pick the right block:** click one of the three guesses, or type any block ID (autocomplete from
  `/api/block_ids`). Picking another block shows "I had that wrong"; picking the first guess confirms
  it. Either way the marker becomes confirmed (solid green outline, check mark), is no longer
  counted as unsure, and the picked block is used in the marker list and the inventory. "Undo my
  pick" reverts. A picked marker is a confirmed block of the project and an example for later boxes
  ([Project memory](#project-memory)). It is saved on disk only by **Save project** (and, with **Share my
  corrections across my builds** on, also put in the local corrections library).
- The marker list has one line per marker on the shown screenshot (**Clear this screenshot** removes
  them); click a line to select that marker. Under it, **Inventory** covers the whole project: one line
  per block type, how many markers, how many of them confirmed (✓), and under it how many are likely
  right, check this and unsure; **Copy list** and **Download CSV** export it.
- Top bar: **Add screenshot**, **Open project**, **Save project**, **Show states**, the project's
  "N to check" count, and "demo mode" when `APP_DEMO=1`. Under the screenshot, the thumbnail strip.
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
python3.11 -m eval.run_learning                               # learning curve, development (k = 0, 10, 20)
python3.11 -m eval.run_learning --set heldout --ks 0,5,10,20 --seeds 1,2 --heldout-ok   # PR #9 item 7
python3.11 -m eval.run_learning report                        # rebuild eval/LEARNING.md, no API calls
python3.11 -m eval.run_evals6 [--set heldout]                 # 6a-6d from stored runs, no API calls
python3.11 -m app.demo_warm                                   # warm the cache for demo mode
python3.11 -m app.demo_warm --recheck                         # warm the demo's re-check step (PR #12)
python3.11 -m eval.run_gate tune|cherry|report                # similarity gate (PR #12)
python3.11 -m eval.run_crossbuild [report]                    # cross-build library eval (PR #12)
python3.11 -m app.pin_assets                                  # pin the block pictures and textures in cache/
```

Every run prints a 3-box smoke test and the projected cost first; `run_learning` also stops if the
projection does not fit PR #9's $30. Responses are cached in `cache/`, so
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

- **The 3D model's shape is an estimate that nothing checks.** On the two builds it looks like the build
  from every side (the cherry blossom house closely; Crimson Hearth roughly: the roof is drawn dark where
  the build's is grey, and the curved roof is straight). The spec is capped at 80 parts, which both builds
  hit.
- **One identify run per part**, on one evidence box, decides every block of the part. Big parts mix
  blocks (see the label check above).
- **Leaves and grass are tinted one plain green** in the 3D view (the game tints them by biome); other
  blocks show one texture on every face (no separate top textures for logs).
- **A critique call can run out of output tokens** (Crimson Hearth's first try did, about $2.74 for
  nothing at a 64,000-token cap). The loop then keeps the last spec.

- **Two builds, 99 labelled boxes.** The PR #9 held-out result is 41 boxes of one cherry blossom house;
  one box is 2.4 points. Each configuration ran once, and answers vary from run to run (Fable's three
  runs on PR #5's development boxes got 19, 18 and 17). Both builds use default textures with shaders.
- **Memory's held-out gain is small and comes only from block types already confirmed** (+9 there, −4
  on not yet confirmed, +5 of 176 in all). The learning curve ran one run per box; the app runs 3 with
  memory, which was not measured. The orderings reveal random boxes. A builder confirms the boxes they
  look at, often the hard ones, which was not simulated.
- **Memory makes requests bigger:** about $0.046 per run with 6 examples against $0.038 without (Fable),
  so about $0.14 per box with 3 runs.
- **Memory can change an answer the builder liked.** In the demo script the front step was flagged
  without memory (`quartz_stairs`, 2 of 3 runs). With one pale-oak trapdoor confirmed it became
  `stone_stairs`, unflagged and still wrong.
- **The unsure flag is a weak warning.** It caught 2 of 15 wrong answers on the PR #9 held-out build and
  3 of 16 on PR #5's. Most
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
  uploads the screenshot again automatically when a box is sent. A project with more than 20
  screenshots falls back to the page's own crops for confirmed blocks on the evicted ones.
- **Saved projects hold full screenshots and every result**; there is no delete button (remove the
  folder under `samples/projects/`).
- **Night needs calibration** (PR #4: 3-9% exact on the night wall without a click). The page shows
  the uncorrected screenshot.
- **Look-alike blocks count as wrong** in the strict score (`stripped_acacia_wood` for
  `stripped_acacia_log`).

## Open decisions

PR #12 (corrections):
1. **Keep the library's examples for block types it does not contain?** On Crimson Hearth they cost 6 of 53 boxes
   (31 → 25); on the cherry blossom house nothing (20 → 20 of 30). Showing library examples only when the nearest
   one is very close, or only their block IDs as options, would need its own test on a third build.
2. **Score the re-check on the 3D parts.** One correction changed 41 of 79 parts' first guesses on cherry_house; the
   parts have no labels, so whether that is better is not measured.
3. **Pin or follow the `blocks` repo?** The pinned pictures keep every cached answer valid; moving to the new
   renders means re-running what is needed live (all evals and the demo).
4. **A third build** is still needed for any fresh number: the gate and the library were tested on boxes used before.

PR #11 (3D model):
1. **Which guess to show first?** The close-up identifier's (now) or the whole-build view's. Neither won on
   both builds (exact 11 vs 17 on the cherry blossom house, 14 vs 7 on Crimson Hearth).
2. **Large parts.** The model put whole walls with trapdoors, lanterns and plants on them into one part
   (cherry "upper walls": 7 labels, one wrong identify run decided all 7). Splitting parts that span several
   evidence boxes, or several identify runs per large part, would cost more calls.
3. **More runs per part** would make "likely right" possible under the app's own rule (about $6 more per
   build with 3 runs).
4. **Rebuild Crimson Hearth on its 7 real screenshots** (about $8-$10), and test on a third build: every
   number here is on boxes already used.

PR #10:
1. **Keep 3 runs now that memory is on?** On 31 held-out boxes, 3 runs with memory got the same 21 as one
   run with memory, at about 3x the cost. The 3 runs are what make **Unsure** (disagreement) and the
   agreement half of **Likely right** possible; with one run no box can be Likely right.
2. **Test the states on a third build.** Every state number so far is on the boxes the 0.75 band was
   seen on.

PR #9 (2 and 4 were done in PR #10):
1. **Keep memory on by default?** It helped on block types already confirmed (51 of 56 vs 42 on the
   held-out build) and hurt slightly on new ones (69 of 120 vs 73), +5 of 176 in all, at about 1.2x
   the cost per run.
2. **Use the model's score as a "sure" mark?** Every box at 0.75 or more was right on both builds (26 of
   26, 4 bands fixed beforehand). The page still calls it "not checked against accuracy".
3. **Add the look-alike flag?** With the given families + same visible texture, OR run disagreement, it
   caught 6 of 15 held-out wrong answers flagging 16 of 41 boxes, against 2 of 15 flagging 5 today.
4. **The demo script's front step** is no longer flagged once memory has one confirmation. Move it before
   the shutter correction if the demo needs a flagged box.

Earlier:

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
