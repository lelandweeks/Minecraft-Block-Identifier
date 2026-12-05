"""Block guesses for the parts of a build spec (A3): the existing identify pipeline on each part's best evidence box.

- Best evidence box: the part's evidence "block" box (tight around one typical block) with the most pixels; a part
  whose evidence has no block box gets no pipeline run.
- One run per part with the app's settings (app/main.app_identify: method, model, effort, options, correction = the
  screenshot's auto-exposure) and memory on. A build reconstructed from screenshots has no confirmed blocks yet, so
  memory adds nothing and the request is the plain pipeline's (app/memory.py).
- Stored per part: the top 3 blocks (app/main.top3_blocks), the score (the top block's confidence), the state
  (app/states.state_of). With one run the app's rule can never say "likely right" (that needs every one of several
  runs to agree), so a part is "check this", or "unsure" when its box is too dark.
- The reconstruction call's own block ID is kept as `fallback_block_id`; it becomes the part's block only when the
  pipeline could not run (no block box, or an error), marked source "reconstruction (fallback)" and state "unsure".
- A part with no evidence stays unknown: no call, no block.
"""
from __future__ import annotations

import asyncio

from app import light, pipeline
from app.client import BudgetExceeded, ModelClient, ModelError
from app.config import settings
from app.model3d import spec as S
from app.states import state_of

VOTES = 1


def best_evidence(p: S.Part) -> S.Evidence | None:
    ev = [e for e in p.evidence if e.block]
    if not ev:
        return None
    return max(ev, key=lambda e: ((e.block[2] - e.block[0]) * (e.block[3] - e.block[1]), -e.screenshot))


async def guess_part(client: ModelClient, p: S.Part, shots, corrections) -> dict:
    from app.main import top3_blocks
    fallback = p.block_id
    e = best_evidence(p)
    if e is None:
        return {"source": "reconstruction (fallback)", "block_id": fallback, "fallback_block_id": fallback,
                "top3": [], "score": None, "state": "unsure", "reason": "no block box in the evidence", "cost": 0.0}
    sh = shots[e.screenshot - 1]
    box = [int(round(v)) for v in e.block]
    try:
        res, cost = await pipeline.identify_box_voted(
            client, sh.img, box, settings.app_method, votes=VOTES, effort=settings.app_effort,
            correction=corrections[e.screenshot - 1], model=settings.app_model or None,
            n_options=settings.app_options, shape_filter=settings.app_shape_filter, memory=None)
    except BudgetExceeded:
        raise
    except ModelError as err:
        return {"source": "reconstruction (fallback)", "block_id": fallback, "fallback_block_id": fallback,
                "top3": [], "score": None, "state": "unsure", "reason": f"identify failed: {err}", "cost": 0.0,
                "screenshot": e.screenshot, "box": box}
    top3 = top3_blocks(res)
    score = top3[0]["confidence"] if top3 else None
    dark = res["block_luma"] < light.DARK_LUMA
    return {"source": "identify", "block_id": res["block_id"], "fallback_block_id": fallback, "top3": top3,
            "score": score, "state": state_of(score, res.get("agreement", 1), res.get("votes", VOTES), dark),
            "block_luma": res["block_luma"], "unsure_reasons": res["unsure_reasons"],
            "screenshot": e.screenshot, "box": box, "cost": cost["cost"], "cost_at_call": cost["cost_at_call"]}


async def guess_all(client: ModelClient, spec: S.BuildSpec, shots, progress=None) -> tuple[S.BuildSpec, float]:
    """Fills part.guess, part.block_id and part.state for every part with evidence. Returns (spec, new spend)."""
    corrections = [light.Correction(light.exposure_gain(s.img)) for s in shots]
    todo = [i for i, p in enumerate(spec.parts) if p.evidence]
    done = 0

    async def one(i):
        nonlocal done
        g = await guess_part(client, spec.parts[i], shots, corrections)
        done += 1
        if progress:
            progress("guesses", done, len(todo))
        return i, g
    results = await asyncio.gather(*(one(i) for i in todo))
    total = 0.0
    for i, g in results:
        p = spec.parts[i]
        p.guess = g
        p.block_id = g["block_id"]
        p.state = g["state"]
        total += g["cost"]
    for p in spec.parts:
        if not p.evidence:
            p.block_id, p.state, p.guess = None, "unknown", None
    return spec, total
