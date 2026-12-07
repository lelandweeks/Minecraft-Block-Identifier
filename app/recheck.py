"""Re-check with my corrections: run every unconfirmed marker and every unconfirmed 3D model part again with the
project's confirmed blocks as examples (app/memory.py). The page drives it (one /api/identify_box request per box,
the memory = the project's confirmed blocks, marker and part corrections alike) and never touches a confirmed block;
the old answer stays with the marker or part (its "history"). No model calls in this file.

Cost shown before running: (markers x the app's runs per box + parts x 1 run) x RUN_USD. RUN_USD = the mean full
price of one memory run in the learning-curve eval (eval/results/results_learning.json, 6 examples, wording A, both builds),
before any prompt-cache discount; a run that hits the disk cache costs nothing.
A part is re-run once, like the 3D build's own guesses (app/model3d/guesses.py VOTES = 1); its new state uses the 3D
model's rule (app/model3d/view.py guess_state) with the reconstruction's own block.
"""
from __future__ import annotations

import json
from functools import lru_cache

from app.config import REPO_ROOT

PART_VOTES = 1
RESULTS = REPO_ROOT / "eval" / "results" / "results_learning.json"


@lru_cache(maxsize=1)
def run_usd() -> float:
    d = json.loads(RESULTS.read_text())
    costs = [r["cost_at_call"] for s in ("dev", "heldout") for seeds in d.get(s, {}).get("runs", {}).get("n=6|w=A", {}).values()
             for k in seeds.values() for r in k.values() if "error" not in r]
    return round(sum(costs) / len(costs), 4)


def estimate(n_markers: int, n_parts: int, votes: int) -> float:
    return round((n_markers * votes + n_parts * PART_VOTES) * run_usd(), 2)
