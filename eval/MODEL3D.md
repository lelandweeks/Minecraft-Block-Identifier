# 3D model of a build: stage A (reconstruction spike, no UI)

Code: `app/model3d/` (spec, renderer, reconstruction calls, block guesses), `eval/run_model3d.py`.
Numbers: `eval/results_model3d.json`. Specs (every round) and images: `samples/model3d/<build>/` (git-ignored).

## What was run

| | Cherry blossom house | Crimson Hearth |
|---|---|---|
| Screenshots sent | 5 | 8 (7 of the build + `IMG_0628`, see below) |
| Critique rounds | 2 (+ final rating) | 1 (+ final rating), see below |
| Model's own rating per round (0-10) | 5, 6, 6 | 5, 6 |
| Round kept | 2 | 1 |
| Parts | 80 | 80 |
| Unknown parts | 0 | 0 |
| Blocks after expansion | 810 | 672 |
| States (one identify run per part) | 80 check this | 80 check this |

Both specs hit the 80-part cap. The model gave evidence to every part, so no part is unknown; nothing checks that
each evidence box really shows its part.

**Crimson Hearth: wrong 8th screenshot.** samples/ holds 7 screenshots of Crimson Hearth; the 8th file used,
`IMG_0628`, is a phone screenshot of a status page, not the build. The model said so in its final rating. No part
has evidence on it, so no part's shape or block rests on it; it cost one call 1 and an extra image in each call.
No 8th Crimson screenshot was found on disk.

**Crimson Hearth: one critique round.** The first critique call ran out of its 64,000 output tokens and returned
nothing (about $2.74 spent, no result). The rerun asked for one round (the prompt allows at most 2) with a 96,000
cap; calls 1 and 2 came from the disk cache.

**States.** With one identify run per part, the app's rule (`app/states.py`) cannot give "likely right" (it needs
several runs that all agree), and no part was too dark, so every part is "check this".

## Label check (block labels only; nothing checks the geometry)

Rule, fixed before any result was seen: a labelled box matches the parts whose evidence box on the same screenshot
contains the label's centre; the part with the smallest such box is taken. Its block (after A3) is compared with
the label. No new calls.

| | Cherry | Crimson |
|---|---|---|
| Labelled boxes that matched a part | 37 of 41 (25 parts) | 43 of 58 (30 parts) |
| Exact block | 11 of 37 | 14 of 43 |
| Same material | 12 of 37 | 15 of 43 |
| Same shape | 24 of 37 | 20 of 43 |
| The reconstruction call's own block, exact | 17 of 37 | 7 of 43 |

On cherry the reconstruction call's own guess (kept only as a fallback) was right more often than the identify
pipeline on the part's evidence box; on Crimson the reverse. Two causes are visible in the rows: one large part
("upper walls") covers labels that are really trapdoors, a lantern and azaleas on the wall, and one identify run on
one box decides every label the part covers (that run said `magenta_terracotta` for the cherry upper walls: 7
labels). Both builds' labels were used before (development and held-out of PR #9), so this is not a fresh test of
anything, and nothing was changed after seeing it.

## Spend (PR #11 budget $25, both ledgers)

| Step | USD |
|---|---|
| Smoke test (one call 1) | 0.0367 |
| Cherry reconstruction (calls 1, 2, 2 critiques, rating) | 5.4312 |
| Cherry block guesses (80 parts) | 3.0250 |
| Crimson reconstruction, first run (calls 1, 2, failed critique) | 3.9694 |
| Crimson reconstruction, rerun (1 critique, rating) | 2.9080 |
| Crimson block guesses (80 parts) | 3.0601 |
| **Total** | **18.4304** |

Spec calls wrote 23k-46k output tokens each (projection assumed 25k at first; corrected after the cherry run).

## Part states in the viewer (stage B)

Each part with evidence has two guesses: the identify pipeline's (one run on its best evidence box) and the
reconstruction call's own block. The user set the rule before these agreement numbers were computed: agreeing parts would be
"likely right" if, when the two agree, the label check's labels were right at least 85% of the time on both builds.
From the existing label check (no new calls; "agree" = the pipeline's top block equals the reconstruction's block):

| | Cherry | Crimson |
|---|---|---|
| Parts where the two guesses agree | 18 of 80 | 8 of 80 |
| Labels in agreeing parts, right | 9 of 12 (75%) | 4 of 5 (80%) |

Under 85% on both builds: **agreement did not help**, so no part is "likely right". The two guesses naming
different materials makes a part "unsure"; every other part with evidence is "check this".

| Parts | Likely right | Check this | Unsure | Unknown |
|---|---|---|---|---|
| Cherry | 0 | 31 | 49 | 0 |
| Crimson | 0 | 9 | 71 | 0 |

The rule was chosen on boxes already used (both builds' labels were used in PRs #5-#10, and the label check above),
so it is not a fresh test. Numbers: `eval/results_model3d.json` (`viewer`, `state_rule`).
