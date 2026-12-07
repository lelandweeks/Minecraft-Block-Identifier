# Evaluation

Every number below comes from a committed result file in `eval/results/`, named beside each table. The scripts in
`eval/` rebuild the per-box reports from those files into `eval/out/` (git-ignored) without model calls; the
commands are at the end. "Exact" means the strict block ID (`stripped_acacia_wood` for `stripped_acacia_log` is
wrong). "The default" is method F with Claude Fable (`claude-fable-5-2`), effort medium, 3 runs per box, majority
material and majority shape.

## 1. Test sets and how each was labeled

| Set | Build | Screenshots | Boxes | Labeled |
|---|---|---|---|---|
| Crimson Hearth | a shader-lit house (WBuilds) | 7 | 58 | by me on `/score`: drag a box around one block, type its block ID |
| Cherry blossom house ("second build") | a second house by the same builder, also with shaders | 5 | 41 | the same way, while pull request #9 was built |
| Shape walls | my own test wall: 4 stone and 4 wood materials as cube, stairs, slab, wall, fence or trapdoor (`eval/shape_wall.py`) | 2 (noon and midnight) | 36 cells each | on `/fixture`: four marker clicks place the grid |

The label files are `samples/fixture_real_*.json` and `samples/fixture_shape_wall_*.json` (git-ignored with the
screenshots, which are not mine to publish, except the shape walls). Which box belongs to which set is fixed in
`eval/real_sets.py`. Default textures, Minecraft Java Edition, no texture packs, in every set.

Pull requests #2 to #4 also used two synthetic daylight fixtures (96 tiles each) with Claude Haiku and Claude Sonnet
and methods that are no longer in the code. Their results are not repeated here; they are at the git tag
`pre-cleanup`.

## 2. What was held out, and when it was frozen

| Round | Chosen on | Held out | Frozen | Used again later |
|---|---|---|---|---|
| Pull request #5 (model, settings, vote, unsure flag) | 27 Crimson Hearth boxes on 4 screenshots | 31 Crimson Hearth boxes on the other 3 | the 27 at the start of #5; three configurations fixed before any held-out result | yes: from #9 on, all 58 are development data |
| Pull request #9 (memory, example count and wording) | the 58 Crimson Hearth boxes | the 41 cherry blossom house boxes | when labeling was finished, before any model call on them | yes: in #10 (states), #11 (3D model) and #12 (gate, library) |

Each held-out configuration ran once and nothing was changed afterwards. Both builds have now been used for
choices, so **a third build would be the first fresh test** of anything chosen after pull request #9.

## 3. Accuracy by model and by build

**By model** (27 development boxes, method F, one run per box, effort medium). Source:
`eval/results/results_real.json`.

| Model | Exact | Material | Shape | Cost per box |
|---|---|---|---|---|
| Claude Haiku | 5 of 27 | 22.2% | 66.7% | $0.0006 |
| Claude Sonnet | 11 of 27 | 48.1% | 70.4% | $0.0106 |
| Claude Opus | 12 of 27 | 51.9% | 81.5% | $0.0280 |
| **Claude Fable** | **19 of 27** | 70.4% | 88.9% | $0.0383 |

These boxes chose the model, so the Fable row is optimistic (compare the held-out rows below).

**Single changes, tried with Claude Sonnet** (27 development boxes, one run; a change was kept only if it gained 2
or more boxes; none did). Source: `eval/results/results_real.json`.

| Change | Exact |
|---|---|
| none (baseline) | 11 of 27 |
| effort high | 9 |
| palette of the screenshot given as a hint | 7 |
| whole screenshot in the shape call | 12 |
| 20 material options instead of 13 | 10 |
| lookup candidates filtered by shape | 11 |

**By build: the default** (3 runs, majority; memory off). Sources: `eval/results/results_real.json`,
`results_heldout.json`, `results_build2.json`, `results_evals6.json`.

| Boxes | Held out when measured? | Single runs (exact) | Default, 3 runs (exact) | Cost per box |
|---|---|---|---|---|
| Crimson Hearth, 27 development | no | 19, 18, 17 | 18 of 27 | $0.1097 |
| Crimson Hearth, 31 | yes (#5) | 15, 14, 14 | **15 of 31** (48%) | $0.1105 |
| Crimson Hearth, all 58 | no | | 33 of 58 (57%) | |
| Cherry blossom house, 41 | yes (#9) | 27, 25, 25 | **26 of 41** (63%) | $0.111 (the three runs) |

On the 31 held-out Crimson Hearth boxes, the PR #4 default (F with Claude Sonnet, one run) got 11 of 31
(`results_heldout.json`). The three runs did not raise accuracy over one run; they are kept for the run-agreement
part of the states (section 4).

**The app as it ships** (memory on, 3 runs) was measured once: cherry blossom house, 10 labels confirmed, the
other 31 boxes scored: **21 of 31**, the same 21 as one run with memory; 3 runs without memory got 19 of 31. Cost
$0.136 per box. Source: `eval/results/results_memory_votes.json`.

## 4. The three states

Each answer shows one state (`app/states.py`): **likely right** when the top block's score (material score times
shape score, means over the 3 runs) is 0.75 or more and the 3 runs agree; **unsure** when the runs disagree or the
box is too dark; **check this** otherwise. Source: `eval/results/results_evals6.json` (stored runs, memory off).

| State | Cherry blossom house (41) | Crimson Hearth (58) |
|---|---|---|
| Likely right | 10 right of 10 | 16 right of 16 |
| Check this | 13 right of 26 | 14 right of 30 |
| Unsure | 3 right of 5 | 3 right of 12 |

The 0.75 band was one of four bands fixed in pull request #9 before its runs were looked at. The states were built
afterwards, on these same 99 boxes, after seeing that band right on 26 of 26. **This table describes these runs; it
is not a test of the rule.** On the memory-on run of section 3, 8 of 31 boxes were likely right (8 right), 23 check
this (13 right), none unsure (`results_memory_votes.json`).

## 5. Does labeling help?

When the builder picks the right block for a marker, that block and its crop become examples for later boxes of the
same build ("project memory", `app/memory.py`: up to 6 confirmed crops nearest in color, at most 2 per block).

**Same build.** Protocol fixed before any result: shuffle the boxes with a seed, reveal the first k labels as
confirmed blocks, identify every remaining box once with memory on, and compare with the same boxes without memory.
Source: `eval/results/results_learning.json`.

| Set | k | Boxes scored | Exact, memory on | Exact, memory off | No-model baseline |
|---|---|---|---|---|---|
| Crimson Hearth (chose 6 examples and wording A) | 10 | 48 | 36 | 29 | 5 |
| | 20 | 38 | 27 | 23 | 3 |
| Cherry blossom house (held out), 2 orderings summed | 5 | 72 | 47 | 46 | 12 |
| | 10 | 62 | 44 | 42 | 13 |
| | 20 | 42 | 29 | 27 | 9 |
| | **all k** | **176** | **120** | **115** | **34** |

On the held-out build, memory helped where the block type was already confirmed (51 of 56 against 42 of 56) and did
slightly worse on block types not yet confirmed (69 of 120 against 73 of 120). The gain is small: 5 of 176. The
no-model baseline (the block of the nearest confirmed crop) is far behind, so the model does the work.

**Similarity gate** (pull request #12): a confirmed crop is shown only when its color distance to the new box is at
most 23.2. Chosen on Crimson Hearth (k = 10: 36 of 48 with either candidate cut-off and with no gate), then run
once on the cherry blossom house: **23 of 31 with the gate, 21 of 31 without**. Kept by a rule set beforehand. Two
boxes of 31 is within what a second run could change. Source: `eval/results/results_gate.json`.

**Across builds** (the corrections library, off by default). Each build's 58 or 41 labels served as the library for
the other build's boxes; one run per box, gate on. Source: `eval/results/results_crossbuild.json`.

| Boxes | Block type | Boxes | Exact, no memory | Exact, library |
|---|---|---|---|---|
| Cherry blossom house (Crimson Hearth library) | in the library | 11 | 7 | 8 |
| | not in the library | 30 | 20 | 20 |
| Crimson Hearth (cherry blossom house library) | in the library | 5 | 3 | 5 |
| | not in the library | 53 | **31** | **25** |

It helped block types already in the library (10 of 16 to 13 of 16) and, on Crimson Hearth, hurt the others (31 to
25 of 53). These are two builds by one builder with similar lighting, both used before. The switch stays off.

## 6. The builder simulation

How many wrong blocks would be left after a builder follows a simple rule. A check fixes a box only if the true block
is among the three guesses shown. Default, memory off. Source: `eval/results/results_evals6.json`.

| Builder rule | Crimson Hearth (58) | Cherry blossom house (41) |
|---|---|---|
| Accepts every first guess | 25 | 15 |
| Checks only flagged boxes | 22 (12 flagged) | 13 (5 flagged) |
| Checks all three guesses on every box | 17 | 10 |

Showing three guesses instead of one lets a careful builder fix about a third of the wrong answers (8 of 25 and 5 of
15). For the rest, the true block was not among the three guesses.

## 7. The 3D model: label check

The 3D tab builds a block model of the whole build from its screenshots (`app/model3d/`), with one identify run per
part. Nothing checks the geometry. The label check compares only block labels: a labeled box matches the part whose
evidence box on the same screenshot contains its center (the smallest such box). Source:
`eval/results/results_model3d.json` (assembled by hand from the run outputs of `eval/run_model3d.py`).

| | Cherry blossom house | Crimson Hearth |
|---|---|---|
| Labels that matched a part | 37 of 41 | 43 of 58 |
| Exact / same material / same shape | 11 / 12 / 24 | 14 / 15 / 20 |
| The reconstruction call's own block, exact | 17 | 7 |
| When the two guesses agree: labels right | 9 of 12 | 4 of 5 |

The rule set beforehand was: if agreement between the two guesses is right at least 85% of the time on both builds,
agreeing parts become "likely right". It was not (75% and 80%), so no part is likely right. Building a model cost
$8.46 (cherry blossom house) and $9.94 (Crimson Hearth, including a first reconstruction run whose critique call ran
out of output tokens). Crimson Hearth's model was built with one unrelated screenshot sent by mistake; no part rests on it.

## 8. What did not work

**Texture lookup on shaded builds.** The app ranks every material by color and pattern against its flat texture
before the second model call. With no model calls (source: `eval/results/shape_filter.json`):

| Boxes | Lookup's top material right | True material in its top 10 |
|---|---|---|
| My plain shape wall, daylight (36) | 21 | 25 |
| My shape wall at midnight (36) | 1 | 3 |
| Crimson Hearth, shader-lit, 27 development | **0** (3 with the shape filter) | 14 |

On shaded builds the lookup only widens the list of options; the second model call picks the material.

**Stated confidence.** An unsure flag from the model's own confidences (material confidence, shape confidence, the
gap between its top two materials, tuned leave-one-screenshot-out on the 27 development boxes) caught 4 of 8 wrong
answers on the held-out folds with one run and 6 of 9 with the vote, under the 75% target set beforehand; nothing beat
"flag everything" (source: `eval/results/unsure_real.json`). The score bands are poorly separated below the top band
(0.25 to 0.50: right 9 of 24 on Crimson Hearth and 9 of 21 on the cherry blossom house; `results_evals6.json`). Only
the top band (0.75 or more, 26 right of 26) is used, and only after the fact (section 4).

**Run agreement.** Most wrong answers were the same in all three runs. On the 31 held-out Crimson Hearth boxes the
"runs disagree" flag marked 4 boxes and caught 3 of 16 wrong answers; the 27 boxes where all three runs agreed held
13 wrong answers (`results_heldout.json`). On the cherry blossom house it caught 2 of 15 (`results_evals6.json`). In
the 3D model, agreement between the two guesses also missed its bar (section 7).

**Calibration.** One click on a known block per screenshot, giving per-channel color factors, did not help Claude
Fable on the shader-lit build: exact 29 of 51 without, 28 of 51 with (5 boxes fixed, 6 broken); development 15 to
12 of 23, held-out 14 to 16 of 28 (`eval/results/results_cal_explore.json`; exploratory, on boxes already used).
With Claude Opus in pull request #4 it went from 7 to 9 of 18 (`results_real.json`). The control was removed from the
app.

## 9. Limits

- **Two builds, one builder, 99 labeled boxes.** Both use default textures with shaders and similar lighting. Nothing
  here measures other builders, texture packs, Bedrock Edition or night scenes.
- **Small samples.** One box is 2.4 points on 41 boxes and 3.2 on 31. Each configuration ran once; Claude Fable's
  three runs on the same 27 boxes got 19, 18 and 17.
- **Reused boxes.** Every number after pull request #9 (states, gate, library, 3D model) is on boxes already used for
  choices.
- **I labeled every box myself**, once, with no second labeler.
- **The 3D model's geometry is not checked**, and its result file was assembled by hand from the run outputs.
- **The lookup, mask and exposure constants** were tuned in pull requests #2 to #4 on the synthetic fixtures; those
  evaluations are at the tag `pre-cleanup`.

## Rebuilding the reports (no model calls)

```bash
python3.11 -m eval.run_real report          # eval/out/REAL_DEV.md (sections 3, 8)
python3.11 -m eval.report_heldout           # eval/out/HELDOUT.md (sections 3, 8)
python3.11 -m eval.run_evals6               # eval/out/EVALS6.md, Crimson Hearth (sections 4, 6, 8)
python3.11 -m eval.run_evals6 --set heldout #   the same for the cherry blossom house
python3.11 -m eval.run_learning report      # eval/out/LEARNING.md (section 5)
python3.11 -m eval.run_gate report          # eval/out/GATE.md (section 5)
python3.11 -m eval.run_crossbuild report    # eval/out/CROSSBUILD.md (section 5)
python3.11 -m eval.run_memory_votes report  # section 3
python3.11 -m eval.unsure_real              # eval/out/UNSURE_REAL.md (section 8)
python3.11 -m eval.cal_report               # eval/out/CAL_EXPLORE.md (section 8)
python3.11 -m eval.shape_filter_eval        # eval/out/SHAPE_FILTER.md (section 8)
```

They need the label files and screenshots in `samples/` and, for the commands that make model calls when a result is
missing, the disk cache in `cache/`. Every one of them was checked to rebuild the committed numbers exactly.
