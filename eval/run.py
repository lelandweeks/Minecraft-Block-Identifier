"""Eval: step 2 accuracy on ground-truth tiles under three reference-picture conditions.

    python -m eval.run               # 10-tile smoke test, cost projection, then the full run
    python -m eval.run --smoke-only  # stop after the smoke test

Tiles are cropped in memory and never written to disk.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from pathlib import Path

from PIL import Image

from app.client import BudgetExceeded, ModelClient, ModelError
from app.config import REPO_ROOT, ConfigError, settings
from app.regions import find_regions
from app.verify import V1_UNSURE_THRESHOLD, is_unsure, verify_region
from eval.equivalences import same_look

# Only the sanctioned fixtures. fixture_a3test01/02.json have wrong labels: never use them.
FIXTURES = ("fixture_a3_groundtruth_01.json", "fixture_a3_groundtruth_02.json")
CONDITIONS = {"A": "none", "B": "texture", "C": "render"}
CONDITION_LABELS = {"A": "A. no reference pictures", "B": "B. flat 16x16 textures (nearest-neighbour to 128)",
                    "C": "C. 128x128 block pictures"}
SMOKE_TILES = 10
MAX_FULL_COST_USD = 5.0
OUT_DIR = REPO_ROOT / "eval"


def load_tiles() -> list[dict]:
    settings.require_groundtruth()
    tiles = []
    for name in FIXTURES:
        path = settings.groundtruth_dir / name
        if not path.is_file():
            raise ConfigError(f"Ground-truth fixture missing: {path}")
        for t in json.loads(path.read_text())["tiles"]:
            tiles.append({"fixture": name.removesuffix(".json"), "row": t["row"], "col": t["col"],
                          "crop": t["crop"], "truth": t["block"], "screenshot": t["screenshot"]})
    return tiles


_images: dict[str, Image.Image] = {}


def tile_image(t: dict) -> Image.Image:
    if t["screenshot"] not in _images:
        _images[t["screenshot"]] = Image.open(t["screenshot"]).convert("RGB")
    return _images[t["screenshot"]].crop(tuple(t["crop"]))


def smoke_subset(tiles: list[dict]) -> list[dict]:
    """5 evenly spaced tiles from each fixture."""
    out = []
    for name in FIXTURES:
        group = [t for t in tiles if t["fixture"] == name.removesuffix(".json")]
        step = len(group) / (SMOKE_TILES // 2)
        out += [group[int(i * step)] for i in range(SMOKE_TILES // 2)]
    return out


async def run_step1(client: ModelClient, tiles: list[dict]) -> None:
    async def one(t):
        if "step1" in t:
            return
        try:
            regions, _, res = await find_regions(client, tile_image(t), single_block=True)
        except BudgetExceeded:
            raise
        except ModelError as e:
            t["step1"] = {"candidates": [], "confidence": 0.0, "error": str(e), "usage": None, "cost": 0.0}
            return
        best = max(regions, key=lambda r: r["confidence"]) if regions else None
        t["step1"] = {"candidates": best["candidates"] if best else [],
                      "confidence": best["confidence"] if best else 0.0,
                      "usage": res.usage, "cost": res.cost_usd, "cached": res.cached}
    await asyncio.gather(*(one(t) for t in tiles))


async def run_condition(client: ModelClient, tiles: list[dict], cond: str) -> None:
    mode = CONDITIONS[cond]

    async def one(t):
        t.setdefault("conds", {})
        if cond in t["conds"]:
            return
        cands = t["step1"]["candidates"]
        try:
            v, res = await verify_region(client, tile_image(t), cands, mode)
        except BudgetExceeded:
            raise
        except ModelError as e:
            t["conds"][cond] = {"top3": [], "reason": "", "error": str(e), "usage": None, "cost": 0.0,
                                "unsure": True}
            return
        t["conds"][cond] = {"top3": v["top3"], "reason": v["reason"], "usage": res.usage,
                            "cost": res.cost_usd, "cached": res.cached,
                            "unsure": is_unsure(cands[0] if cands else None, v["top3"])}
    await asyncio.gather(*(one(t) for t in tiles))


def sum_usage(items: list[dict | None]) -> dict:
    keys = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    tot = {k: 0 for k in keys}
    for u in items:
        if u:
            for k in keys:
                tot[k] += u[k]
    return tot


def score(tiles: list[dict], cond: str) -> dict:
    n = len(tiles)
    res = {"n_tiles": n, "errors": sum(1 for t in tiles if "error" in t["conds"][cond])}
    for kind, match in (("strict", lambda a, b: a == b), ("look_identical", same_look)):
        right1 = [bool(t["conds"][cond]["top3"]) and match(t["conds"][cond]["top3"][0]["block_id"], t["truth"])
                  for t in tiles]
        right3 = [any(match(g["block_id"], t["truth"]) for g in t["conds"][cond]["top3"]) for t in tiles]
        flagged = [t["conds"][cond]["unsure"] for t in tiles]
        wrong = [not r for r in right1]
        n_wrong, n_flag = sum(wrong), sum(flagged)
        res[kind] = {
            "top1_accuracy": sum(right1) / n,
            "top3_accuracy": sum(right3) / n,
            "wrong_flagged_unsure": (sum(f and w for f, w in zip(flagged, wrong)) / n_wrong) if n_wrong else None,
            "flags_on_right_answers": (sum(f and r for f, r in zip(flagged, right1)) / n_flag) if n_flag else None,
            "n_wrong": n_wrong, "n_flagged": n_flag,
        }
    usage = sum_usage([t["conds"][cond]["usage"] for t in tiles])
    res["tokens"] = usage
    res["cost_usd"] = sum(t["conds"][cond]["cost"] for t in tiles)
    conf = Counter((t["truth"], t["conds"][cond]["top3"][0]["block_id"] if t["conds"][cond]["top3"] else "(none)")
                   for t in tiles
                   if not t["conds"][cond]["top3"] or t["conds"][cond]["top3"][0]["block_id"] != t["truth"])
    res["top_confusions"] = [{"truth": a, "predicted": b, "count": c, "look_identical": same_look(a, b)}
                             for (a, b), c in conf.most_common(20)]
    return res


def per_tile_costs(tiles: list[dict]) -> dict:
    n = len(tiles)
    out = {"step1": sum(t["step1"]["cost"] for t in tiles) / n}
    for c in CONDITIONS:
        out[c] = sum(t["conds"][c]["cost"] for t in tiles) / n
    out["total"] = sum(out.values())
    return out


def pct(x) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def write_reports(tiles: list[dict], results: dict, step1_usage: dict, step1_cost: float, winner: str,
                  elapsed: float) -> None:
    payload = {
        "model": settings.model_id, "unsure_threshold": V1_UNSURE_THRESHOLD,
        "fixtures": list(FIXTURES), "n_tiles": len(tiles),
        "run_finished": time.strftime("%Y-%m-%d %H:%M:%S"), "wall_seconds": round(elapsed, 1),
        "step1_shared": {"tokens": step1_usage, "cost_usd": step1_cost,
                         "empty_candidate_tiles": sum(1 for t in tiles if not t["step1"]["candidates"])},
        "conditions": {c: {"label": CONDITION_LABELS[c], **results[c]} for c in CONDITIONS},
        "winner_by_strict_top1": winner,
        "tiles": [{"fixture": t["fixture"], "row": t["row"], "col": t["col"], "truth": t["truth"],
                   "step1_candidates": t["step1"]["candidates"],
                   "conditions": {c: {k: t["conds"][c].get(k) for k in ("top3", "unsure", "reason", "error")}
                                  for c in CONDITIONS}} for t in tiles],
    }
    (OUT_DIR / "results.json").write_text(json.dumps(payload, indent=1))

    L = [f"# Eval results", "",
         f"Model `{settings.model_id}`, {len(tiles)} tiles from `{FIXTURES[0]}` and `{FIXTURES[1]}`, "
         f"unsure threshold {V1_UNSURE_THRESHOLD}. Run finished {payload['run_finished']}.",
         "Step 2 only, with candidates from a step-1-style call on each tile. "
         "\"Look-identical\" counts `infested_X`=`X`, `waxed_X`=`X`, `petrified_oak_slab`=`oak_slab` as correct.", "",
         "| Condition | Top-1 strict | Top-1 look-identical | Top-3 strict | Top-3 look-identical "
         "| Wrong answers flagged unsure (strict / LI) | Flags on right answers (strict / LI) "
         "| Tokens in / out / cache read | Cost |",
         "|---|---|---|---|---|---|---|---|---|"]
    for c in CONDITIONS:
        r = results[c]; s = r["strict"]; li = r["look_identical"]; tk = r["tokens"]
        L.append(f"| {CONDITION_LABELS[c]} | {pct(s['top1_accuracy'])} | {pct(li['top1_accuracy'])} "
                 f"| {pct(s['top3_accuracy'])} | {pct(li['top3_accuracy'])} "
                 f"| {pct(s['wrong_flagged_unsure'])} / {pct(li['wrong_flagged_unsure'])} "
                 f"| {pct(s['flags_on_right_answers'])} / {pct(li['flags_on_right_answers'])} "
                 f"| {tk['input_tokens']:,} / {tk['output_tokens']:,} / {tk['cache_read_input_tokens']:,} "
                 f"| ${r['cost_usd']:.4f} |")
    L += ["", f"Shared step-1 tile calls: {step1_usage['input_tokens']:,} input, {step1_usage['output_tokens']:,} output, "
          f"{step1_usage['cache_read_input_tokens']:,} cache-read, {step1_usage['cache_creation_input_tokens']:,} cache-write tokens, "
          f"${step1_cost:.4f}. Errors per condition: " + ", ".join(f"{c}={results[c]['errors']}" for c in CONDITIONS) + ".",
          "", f"**Best strict top-1: condition {winner} ({CONDITION_LABELS[winner]}).** "
          "The web app uses this condition by default.", ""]
    for c in CONDITIONS:
        L += [f"## 20 most common confusions, condition {c}", "", "| True block | Predicted top-1 | Count | Look-identical |",
              "|---|---|---|---|"]
        L += [f"| `{x['truth']}` | `{x['predicted']}` | {x['count']} | {'yes' if x['look_identical'] else ''} |"
              for x in results[c]["top_confusions"]]
        L.append("")
    (OUT_DIR / "RESULTS.md").write_text("\n".join(L))


async def main(smoke_only: bool) -> int:
    client = ModelClient()
    tiles = load_tiles()
    print(f"Loaded {len(tiles)} tiles. {client.spend.summary()}")

    # ---- smoke test ----
    smoke = smoke_subset(tiles)
    await run_step1(client, smoke)
    for c in CONDITIONS:
        await run_condition(client, smoke, c)
    pt = per_tile_costs(smoke)
    print("Smoke test (10 tiles), measured cost per tile: "
          + ", ".join(f"{k}=${v:.6f}" for k, v in pt.items()))
    projected = pt["total"] * len(tiles)
    print(f"Projected full eval cost ({len(tiles)} tiles, all 3 conditions + step 1): ${projected:.4f}")
    print(client.spend.summary())
    if projected > MAX_FULL_COST_USD:
        print(f"STOP: projected cost ${projected:.2f} is over ${MAX_FULL_COST_USD:.2f}. Not running the full eval.")
        return 2
    if smoke_only:
        return 0

    # ---- full run (smoke tiles come from the disk cache) ----
    t0 = time.time()
    await run_step1(client, tiles)
    print("step 1 done. " + client.spend.summary())
    for c in CONDITIONS:
        await run_condition(client, tiles, c)
        print(f"condition {c} done. " + client.spend.summary())

    results = {c: score(tiles, c) for c in CONDITIONS}
    winner = max(CONDITIONS, key=lambda c: (results[c]["strict"]["top1_accuracy"],
                                            results[c]["look_identical"]["top1_accuracy"]))
    step1_usage = sum_usage([t["step1"]["usage"] for t in tiles])
    step1_cost = sum(t["step1"]["cost"] for t in tiles)
    write_reports(tiles, results, step1_usage, step1_cost, winner, time.time() - t0)
    for c in CONDITIONS:
        s = results[c]["strict"]; li = results[c]["look_identical"]
        print(f"{c}: top1 {pct(s['top1_accuracy'])} (LI {pct(li['top1_accuracy'])}), "
              f"top3 {pct(s['top3_accuracy'])} (LI {pct(li['top3_accuracy'])}), errors {results[c]['errors']}")
    print(f"Winner by strict top-1: {winner}. Wrote eval/results.json and eval/RESULTS.md")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke-only", action="store_true")
    args = ap.parse_args()
    try:
        sys.exit(asyncio.run(main(args.smoke_only)))
    except (ConfigError, BudgetExceeded) as e:
        print(f"STOPPED: {e}")
        sys.exit(1)
