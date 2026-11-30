"""Eval v2: condition D (texture lookup only) and E (new candidate set + Claude Haiku choosing).

    python -m eval.run_de               # 10-tile smoke test and projected cost, then the full run
    python -m eval.run_de --smoke-only  # stop after the smoke test

Conditions A, B and C are NOT rerun: their per-tile results are read from eval/results.json (the
first run, written by `python -m eval.run`). Claude Haiku's own top 3 guesses for each tile are the
first 3 candidates of the step-1-style call stored in that same file.

Writes eval/results_de.json (per tile, block IDs and model reasons only) and eval/RESULTS.md (all five
conditions). Tiles are cropped in memory and never written to disk.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter

from app import assets, lookup
from app.client import BudgetExceeded, ModelClient, ModelError, ToolResult
from app.config import ConfigError, settings
from app.verify import V1_UNSURE_THRESHOLD, candidate_set, is_unsure, verify_region
from eval.equivalences import same_look
from eval.run import OUT_DIR, load_tiles, pct, smoke_subset, sum_usage, tile_image
from eval.unsure import section as unsure_section, tune as tune_unsure

FIX1, FIX2 = "fixture_a3_groundtruth_01", "fixture_a3_groundtruth_02"
BASELINE = ("A", "B", "C")
NEW = ("D", "E")
LABELS = {
    "A": "A. no reference pictures",
    "B": "B. flat 16x16 textures",
    "C": "C. 128x128 block pictures",
    "D": "D. texture lookup only, no model",
    "E": "E. lookup top 10 + Haiku top 3, Haiku chooses with 128x128 pictures",
}
MAX_FULL_COST_USD = 2.0
MATCHES = (("strict", lambda a, b: a == b), ("look_identical", same_look))


def tkey(t: dict) -> tuple:
    return (t["fixture"], t["row"], t["col"])


def load() -> tuple[list[dict], dict]:
    """Tiles from the fixtures, joined with the first run's per-tile results."""
    base = json.loads((OUT_DIR / "results.json").read_text())
    by_key = {tkey(t): t for t in base["tiles"]}
    tiles = load_tiles()
    for t in tiles:
        b = by_key[tkey(t)]
        assert b["truth"] == t["truth"], tkey(t)
        t["step1_candidates"] = b["step1_candidates"]
        t["conds"] = {c: b["conditions"][c] for c in BASELINE}
        # v1 option set, recomputed with the same deterministic function step 2 used.
        t["v1_options"] = assets.select_references(b["step1_candidates"]) if b["step1_candidates"] else []
    return tiles, base


def run_lookup(tiles: list[dict]) -> None:
    for t in tiles:
        if "lookup" in t:
            continue
        top = lookup.lookup(tile_image(t), k=lookup_k())
        t["lookup"] = [[b, round(d, 6)] for b, d in top]
        t["e_options"] = candidate_set([b for b, _ in top], t["step1_candidates"])
        t["conds"]["D"] = {"top3": [{"block_id": b, "distance": d} for b, d in t["lookup"][:3]],
                           "unsure": None, "reason": "", "usage": None, "cost": 0.0}


def lookup_k() -> int:
    from app.verify import LOOKUP_CANDIDATES
    return LOOKUP_CANDIDATES


async def run_e(client: ModelClient, tiles: list[dict]) -> None:
    async def one(t):
        if "E" in t["conds"]:
            return
        s1 = t["step1_candidates"]
        try:
            v, res = await verify_region(client, tile_image(t), s1, "render", options=t["e_options"])
        except BudgetExceeded:
            raise
        except ModelError as e:
            t["conds"]["E"] = {"top3": [], "reason": "", "error": str(e), "usage": None, "cost": 0.0, "unsure": True}
            return
        t["conds"]["E"] = {"top3": v["top3"], "reason": v["reason"], "usage": res.usage, "cost": res.cost_usd,
                           "cached": res.cached, "unsure": is_unsure(s1[0] if s1 else None, v["top3"])}
    await asyncio.gather(*(one(t) for t in tiles))


# ---------- scoring ----------

def top_ids(t: dict, cond: str) -> list[str]:
    return [g["block_id"] for g in t["conds"][cond]["top3"]]


def options_for(t: dict, cond: str) -> list[str] | None:
    if cond in BASELINE:
        return t["v1_options"]
    if cond == "E":
        return t["e_options"]
    return None  # D has no model step and no option set


def score(tiles: list[dict], cond: str, base_cond: dict | None = None) -> dict:
    n = len(tiles)
    res = {"n_tiles": n, "errors": sum(1 for t in tiles if t["conds"][cond].get("error"))}
    for kind, match in MATCHES:
        right1 = [bool(top_ids(t, cond)) and match(top_ids(t, cond)[0], t["truth"]) for t in tiles]
        right3 = [any(match(b, t["truth"]) for b in top_ids(t, cond)) for t in tiles]
        r = {"top1_accuracy": sum(right1) / n, "top3_accuracy": sum(right3) / n, "top1_right": sum(right1)}
        opts = [options_for(t, cond) for t in tiles]
        if opts[0] is not None:
            hits = sum(any(match(b, t["truth"]) for b in o) for t, o in zip(tiles, opts))
            r["candidate_recall"], r["candidate_hits"] = hits / n, hits
        flags = [t["conds"][cond]["unsure"] for t in tiles]
        if None not in flags:
            wrong = [not x for x in right1]
            nw, nf = sum(wrong), sum(flags)
            r["wrong_flagged_unsure"] = sum(f and w for f, w in zip(flags, wrong)) / nw if nw else None
            r["flags_on_right_answers"] = sum(f and not w for f, w in zip(flags, wrong)) / nf if nf else None
        res[kind] = r
    if cond in BASELINE and base_cond:
        res["tokens"], res["cost_usd"] = base_cond["tokens"], base_cond["cost_usd"]
    else:
        res["tokens"] = sum_usage([t["conds"][cond].get("usage") for t in tiles])
        res["cost_usd"] = sum(t["conds"][cond].get("cost", 0.0) for t in tiles)
    conf = Counter((t["truth"], top_ids(t, cond)[0] if top_ids(t, cond) else "(none)") for t in tiles
                   if not top_ids(t, cond) or top_ids(t, cond)[0] != t["truth"])
    res["top_confusions"] = [{"truth": a, "predicted": b, "count": c, "look_identical": same_look(a, b),
                              "same_texture": b != "(none)" and lookup.same_texture(a, b)}
                             for (a, b), c in conf.most_common(20)]
    return res


def candidate_breakdown(tiles: list[dict]) -> dict:
    """Where the true block came from in E's candidate set (strict)."""
    out = Counter()
    for t in tiles:
        lk = [b for b, _ in t["lookup"]]
        md = t["step1_candidates"][:3]
        in_set = t["truth"] in t["e_options"]
        src = ("both" if t["truth"] in lk and t["truth"] in md else "lookup only" if t["truth"] in lk
               else "Haiku only" if t["truth"] in md else "neither")
        out[src if in_set else "neither" if src == "neither" else f"{src} (cut by cap)"] += 1
    return dict(out)


# ---------- reports ----------

def fmt_flag(r: dict, k: str) -> str:
    return pct(r[k]) if k in r else "—"


def write_reports(tiles: list[dict], base: dict, results: dict, per_fixture: dict, breakdown: dict,
                  unsure: dict, elapsed: float) -> None:
    payload = {
        "model": settings.model_id, "v1_unsure_threshold": V1_UNSURE_THRESHOLD,
        "lookup_method": lookup.DEFAULT_METHOD, "lookup_params": lookup.PARAMS,
        "n_tiles": len(tiles), "run_finished": time.strftime("%Y-%m-%d %H:%M:%S"), "wall_seconds": round(elapsed, 1),
        "baseline_source": "eval/results.json (first run; A, B, C not rerun)",
        "conditions": {c: {"label": LABELS[c], **results[c]} for c in BASELINE + NEW},
        "per_fixture": per_fixture, "e_candidate_sources": breakdown, "unsure_flag": unsure,
        "tiles": [{"fixture": t["fixture"], "row": t["row"], "col": t["col"], "truth": t["truth"],
                   "step1_candidates": t["step1_candidates"], "lookup_top10": t["lookup"],
                   "e_options": t["e_options"],
                   "conditions": {c: {k: t["conds"][c].get(k) for k in ("top3", "unsure", "reason", "error")}
                                  for c in NEW}} for t in tiles],
    }
    (OUT_DIR / "results_de.json").write_text(json.dumps(payload, indent=1))

    L = ["# Eval results", "",
         f"Model `{settings.model_id}`. {len(tiles)} tiles from `fixture_a3_groundtruth_01` and "
         "`fixture_a3_groundtruth_02` (96 each), one block face per tile.",
         f"A, B and C are the first run ({base['run_finished']}), read from `eval/results.json`, not rerun. "
         f"D and E are from `python -m eval.run_de`, finished {payload['run_finished']}.",
         "\"LI\" = look-identical blocks count as correct (`infested_X`=`X`, `waxed_X`=`X`, "
         "`petrified_oak_slab`=`oak_slab`).",
         "Candidate recall = share of tiles whose true block was among the options the model chose from "
         "(A–C: step-1 candidates + look-alikes; E: lookup top 10 + Haiku top 3, max 12). D has no model step.",
         f"Unsure flag here is the v1 rule for every model condition: top confidence < {V1_UNSURE_THRESHOLD} "
         "or the step-1 top guess differs from the final top guess. The tuned flag that uses lookup distance "
         "is reported separately below.",
         "**The texture lookup used by D and E was tuned on fixture 01** (see `eval/LOOKUP.md`), so the "
         "fixture 02 columns are the fair comparison.", "",
         "## All five conditions, 192 tiles", "",
         "| Condition | Top-1 strict | Top-1 LI | Top-3 strict | Top-3 LI | Candidate recall (strict / LI) "
         "| Wrong answers flagged unsure (strict / LI) | Flags on right answers (strict / LI) | Tokens in / out | Cost |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for c in BASELINE + NEW:
        r = results[c]; s = r["strict"]; li = r["look_identical"]; tk = r["tokens"]
        cand = f"{pct(s['candidate_recall'])} / {pct(li['candidate_recall'])}" if "candidate_recall" in s else "—"
        L.append(f"| {LABELS[c]} | {pct(s['top1_accuracy'])} | {pct(li['top1_accuracy'])} | {pct(s['top3_accuracy'])} "
                 f"| {pct(li['top3_accuracy'])} | {cand} | {fmt_flag(s, 'wrong_flagged_unsure')} / {fmt_flag(li, 'wrong_flagged_unsure')} "
                 f"| {fmt_flag(s, 'flags_on_right_answers')} / {fmt_flag(li, 'flags_on_right_answers')} "
                 f"| {tk['input_tokens']:,} / {tk['output_tokens']:,} | ${r['cost_usd']:.4f} |")
    L += ["", "D's flag columns are blank because it has no confidence or step-1 guess; its flag is the lookup "
          "distance threshold in the unsure-flag section.", "",
          "## Per fixture", "",
          "| Condition | 01 top-1 strict | 01 top-1 LI | 01 top-3 strict | 02 top-1 strict | 02 top-1 LI | 02 top-3 strict "
          "| 02 candidate recall (strict) |", "|---|---|---|---|---|---|---|---|"]
    for c in BASELINE + NEW:
        a, b = per_fixture[c][FIX1], per_fixture[c][FIX2]
        cand = pct(b["strict"]["candidate_recall"]) if "candidate_recall" in b["strict"] else "—"
        L.append(f"| {LABELS[c]} | {pct(a['strict']['top1_accuracy'])} | {pct(a['look_identical']['top1_accuracy'])} "
                 f"| {pct(a['strict']['top3_accuracy'])} | {pct(b['strict']['top1_accuracy'])} "
                 f"| {pct(b['look_identical']['top1_accuracy'])} | {pct(b['strict']['top3_accuracy'])} | {cand} |")
    n = len(tiles)
    L += ["", "## Where E's true block came from (strict, 192 tiles)", "",
          "| Source | Tiles |", "|---|---|"]
    L += [f"| {k} | {v} ({100 * v / n:.1f}%) |" for k, v in sorted(breakdown.items(), key=lambda kv: -kv[1])]
    L += [""] + unsure_section(unsure)
    for c in ("E", "D"):
        L += [f"## 20 most common confusions, condition {c}", "",
              "| True block | Predicted top-1 | Count | Look-identical | Same flat texture |", "|---|---|---|---|---|"]
        L += [f"| `{x['truth']}` | `{x['predicted']}` | {x['count']} | {'yes' if x['look_identical'] else ''} "
              f"| {'yes' if x['same_texture'] else ''} |" for x in results[c]["top_confusions"]]
        L.append("")
    L += ["The A, B and C confusion tables from the first run are in `eval/results.json` "
          "(`conditions.<X>.top_confusions`).", ""]
    (OUT_DIR / "RESULTS.md").write_text("\n".join(L))


async def main(smoke_only: bool) -> int:
    client = ModelClient()
    tiles, base = load()
    print(f"Loaded {len(tiles)} tiles + first-run results. {client.spend.summary()}")

    smoke = smoke_subset(tiles)
    run_lookup(smoke)
    await run_e(client, smoke)
    new_cost = [t["conds"]["E"]["cost"] for t in smoke if not t["conds"]["E"].get("cached")]
    per_tile = sum(t["conds"]["E"]["cost"] for t in smoke) / len(smoke)
    projected = per_tile * len(tiles)
    print(f"Smoke test (10 tiles): E measured ${per_tile:.6f} per tile ({len(new_cost)} new calls); D costs $0.")
    print(f"Projected full E cost ({len(tiles)} tiles): ${projected:.4f}. {client.spend.summary()}")
    if projected > MAX_FULL_COST_USD:
        print(f"STOP: projected ${projected:.2f} is over ${MAX_FULL_COST_USD:.2f}.")
        return 2
    if smoke_only:
        return 0

    t0 = time.time()
    run_lookup(tiles)
    await run_e(client, tiles)
    print("E done. " + client.spend.summary())
    results = {c: score(tiles, c, base["conditions"].get(c)) for c in BASELINE + NEW}
    per_fixture = {c: {f: score([t for t in tiles if t["fixture"] == f], c) for f in (FIX1, FIX2)}
                   for c in BASELINE + NEW}
    unsure = tune_unsure(tiles)
    write_reports(tiles, base, results, per_fixture, candidate_breakdown(tiles), unsure, time.time() - t0)
    print(f"Unsure flag tuned on fixture 01: E T_conf={unsure['E']['conf_threshold']}, "
          f"T_dist={unsure['E']['dist_threshold']:.4f}; D T_dist={unsure['D']['dist_threshold']:.4f}")
    for c in BASELINE + NEW:
        s, li = results[c]["strict"], results[c]["look_identical"]
        f2 = per_fixture[c][FIX2]["strict"]
        print(f"{c}: top1 {pct(s['top1_accuracy'])} (LI {pct(li['top1_accuracy'])}), top3 {pct(s['top3_accuracy'])}, "
              f"cand {pct(s['candidate_recall']) if 'candidate_recall' in s else '-'}, "
              f"fixture02 top1 {pct(f2['top1_accuracy'])}, errors {results[c]['errors']}")
    print("Wrote eval/results_de.json and eval/RESULTS.md")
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
