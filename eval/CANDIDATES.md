# Step 2 candidate recall

Share of tiles whose true block is among the options step 2 chooses from. No API calls: Haiku's top 3 are the first 3 candidates of the step-1-style call stored in `eval/results.json`. The lookup was tuned on fixture 01 (`eval/LOOKUP.md`), so fixture 02 is the fair column.

| Candidate set | Mean size | Fixture 01 strict | Fixture 02 strict | All 192 strict | All 192 LI |
|---|---|---|---|---|---|
| v1 set (step-1 candidates + look-alikes, used by A-C) | 12.0 | 46/96 (47.9%) | 45/96 (46.9%) | 91/192 (47.4%) | 97/192 (50.5%) |
| Haiku top 3 only | 3.0 | 37/96 (38.5%) | 34/96 (35.4%) | 71/192 (37.0%) | 76/192 (39.6%) |
| lookup top 10 only | 10.0 | 68/96 (70.8%) | 81/96 (84.4%) | 149/192 (77.6%) | 154/192 (80.2%) |
| new set (lookup top 10 + Haiku top 3, max 12) | 11.7 | 73/96 (76.0%) | 83/96 (86.5%) | 156/192 (81.2%) | 162/192 (84.4%) |

Where the true block came from in the new set (strict, all 192 tiles; a block found by both sources counts once):

| Source | Tiles |
|---|---|
| lookup only | 87 |
| both | 62 |
| neither | 34 |
| Haiku only | 9 |

True block found by a source but dropped by the cap of 12: 2 tiles.
