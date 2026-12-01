"""Eval: conditions F (material + shape pipeline, Claude Haiku) and G (same, Claude Sonnet).

    python -m eval.run_fg F --smoke-only     # 10-tile smoke test + projected cost, no full run
    python -m eval.run_fg F                  # smoke test, projection, then the full run if it fits the budget
    python -m eval.run_fg G
    python -m eval.run_fg H                  # lookup material + call-1 shape (one Haiku call)
    python -m eval.run_fg H2all --only fixture01   # H2 with the material call on every tile: tunes H2 (eval/h2_tune.py)
    python -m eval.run_fg H2                 # H2 with the tuned closeness threshold
    python -m eval.run_fg report             # no API calls: rebuild eval/RESULTS_FG.md from the cache

Tiles: the 192 ground-truth tiles (fixture 01 + 02, box = the fixture's crop) and, when they exist, the
shape-wall fixtures in samples/ (fixture_shape_wall_plain.json, fixture_shape_wall_night.json).
Conditions A-E are NOT rerun: their numbers are read from eval/results_de.json.
Every model response is cached in cache/responses, so a rerun only pays for calls not made before.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

from app import shapes
from app.client import BudgetExceeded, ModelClient, ModelError, PRICES
from app.config import REPO_ROOT, ConfigError, settings
from app.pipeline import MODELS, identify_box
from eval.equivalences import same_look
from eval.run import load_tiles, pct, smoke_subset, sum_usage

EFFORT = "medium"   # both models; Haiku's default, one step below Sonnet's default
FIX1, FIX2 = "fixture_a3_groundtruth_01", "fixture_a3_groundtruth_02"
WALLS = ("shape_wall_plain", "shape_wall_night")
OUT_JSON = REPO_ROOT / "eval" / "results_fg.json"
OUT_MD = REPO_ROOT / "eval" / "RESULTS_FG.md"
LABELS = {
    "A": "A. no reference pictures", "B": "B. flat 16x16 textures", "C": "C. 128x128 block pictures",
    "D": "D. texture lookup only, no model",
    "E": "E. lookup top 10 + Haiku top 3, Haiku chooses with 128x128 pictures",
    "F": "F. material + shape, Claude Haiku (both calls)",
    "G": "G. material + shape, Claude Sonnet (both calls)",
    "H": "H. lookup material + Haiku shape, no material call (proposed after fixture 02 results were seen)",
    "H2": "H2. as H, Haiku decides between the lookup's top 5 when the top two are close",
}
CONDS = ("F", "G", "H", "H2")
# Run-only variant: H2 with the material call on every tile, used only to tune H2's threshold on fixture 01.
METHOD_OF = {"H2all": ("H2", float("inf"))}


# ---------- tiles ----------

def gt_tiles() -> list[dict]:
    out = []
    for t in load_tiles():
        out.append({**t, "box": t["crop"], "material": shapes.material_of(t["truth"]),
                    "shape": shapes.shape_of(t["truth"]), "set": t["fixture"]})
    return out


def wall_tiles() -> dict[str, list[dict]]:
    out = {}
    for name in WALLS:
        p = REPO_ROOT / "samples" / f"fixture_{name}.json"
        if not p.is_file():
            continue
        fx = json.loads(p.read_text())
        shot = str(REPO_ROOT / fx["screenshot"]) if not Path(fx["screenshot"]).is_absolute() else fx["screenshot"]
        out[name] = [{"fixture": name, "set": name, "row": c["row"], "col": c["col"], "box": c["box"],
                      "truth": c["block_id"], "material": c["material"], "shape": c["shape"], "screenshot": shot}
                     for c in fx["cells"]]
    return out


_imgs: dict[str, Image.Image] = {}


def image(t: dict) -> Image.Image:
    if t["screenshot"] not in _imgs:
        _imgs[t["screenshot"]] = Image.open(t["screenshot"]).convert("RGB")
    return _imgs[t["screenshot"]]


def tkey(t: dict) -> str:
    return f"{t['set']}|{t['row']}|{t['col']}"


# ---------- running ----------

async def run(client: ModelClient, tiles: list[dict], cond: str, store: dict) -> None:
    method, close = METHOD_OF.get(cond, (cond, None))

    async def one(t):
        k = tkey(t)
        if k in store:
            return
        try:
            res, cost = await identify_box(client, image(t), t["box"], method, EFFORT, close)
        except BudgetExceeded:
            raise
        except ModelError as e:
            store[k] = {"error": str(e), "cost": 0.0, "cost_at_call": 0.0, "usage": []}
            return
        # Numbers and block IDs only (PR #4): no reason sentences, face labels or unsure-reason texts.
        store[k] = {**{x: res[x] for x in ("block_id", "exact", "material", "materials_top3", "shape",
                                            "shape_confidence", "model_guesses", "options", "unsure", "material_call",
                                            "lookup_gap")},
                    "lookup_top10": [[x["material"], x["distance"]] for x in res["lookup"]["top"]],
                    "cost": cost["cost"], "cost_at_call": cost["cost_at_call"], "usage": cost["usage"]}
    todo = [t for t in tiles if tkey(t) not in store]
    if todo:   # one call first, so the system-prompt cache is written once, not by every concurrent call
        await one(todo[0])
    await asyncio.gather(*(one(t) for t in todo[1:]))


def same_shape(a: str | None, b: str | None) -> bool:
    """cube and pillar both look like a full block; compose() treats them alike."""
    return a == b or (a in shapes.FULL and b in shapes.FULL)


def top3_blocks(r: dict) -> list[str]:
    return [shapes.compose(m["material"], r["shape"])["block_id"] for m in r.get("materials_top3", [])]


def score(tiles: list[dict], store: dict) -> dict:
    rs = [(t, store.get(tkey(t), {"error": "not run"})) for t in tiles]
    n = len(rs)
    ok = [(t, r) for t, r in rs if "error" not in r]
    out = {"n_tiles": n, "errors": n - len(ok)}
    for kind, match in (("strict", lambda a, b: a == b), ("look_identical", same_look)):
        out[kind] = {
            "top1": sum(match(r["block_id"], t["truth"]) for t, r in ok) / n,
            "top3": sum(any(match(b, t["truth"]) for b in top3_blocks(r)) for t, r in ok) / n,
        }
    out["material"] = sum(r["material"] == t["material"] for t, r in ok) / n
    out["material_top3"] = sum(any(m["material"] == t["material"] for m in r["materials_top3"]) for t, r in ok) / n
    out["shape"] = sum(same_shape(r["shape"], t["shape"]) for t, r in ok) / n
    out["shape_exact_label"] = sum(r["shape"] == t["shape"] for t, r in ok) / n
    out["candidate_recall"] = sum(t["material"] in r["options"] for t, r in ok) / n
    out["lookup_recall10"] = sum(t["material"] in [x[0] for x in r["lookup_top10"]] for t, r in ok) / n
    out["cost_usd"] = sum(r.get("cost_at_call", 0.0) for _, r in rs)
    out["tokens"] = sum_usage([u for _, r in rs for u in r.get("usage", [])])
    conf = Counter((t["truth"], r["block_id"]) for t, r in ok if r["block_id"] != t["truth"])
    out["top_confusions"] = [{"truth": a, "predicted": b, "count": c} for (a, b), c in conf.most_common(20)]
    return out


def breakdown(tiles: list[dict], store: dict, field: str) -> dict:
    groups = defaultdict(list)
    for t in tiles:
        groups[t[field]].append(t)
    out = {}
    for g, ts in sorted(groups.items()):
        rs = [store.get(tkey(t), {"error": 1}) for t in ts]
        ok = [(t, r) for t, r in zip(ts, rs) if "error" not in r]
        n = len(ts)
        out[g] = {"n": n, "material": sum(r["material"] == t["material"] for t, r in ok) / n,
                  "shape": sum(same_shape(r["shape"], t["shape"]) for t, r in ok) / n,
                  "exact": sum(r["block_id"] == t["truth"] for t, r in ok) / n,
                  "material_top3": sum(any(m["material"] == t["material"] for m in r["materials_top3"]) for t, r in ok) / n,
                  "shapes_said": dict(Counter(r["shape"] for _, r in ok))}
    return out


# ---------- storage ----------

def load_store() -> dict:
    if OUT_JSON.is_file():
        return json.loads(OUT_JSON.read_text()).get("tiles", {})
    return {}


def save_store(store: dict, extra: dict | None = None) -> None:
    payload = json.loads(OUT_JSON.read_text()) if OUT_JSON.is_file() else {}
    payload.update(extra or {})
    payload["tiles"] = store
    OUT_JSON.write_text(json.dumps(payload, separators=(",", ":")))


# ---------- report ----------

def refresh_unsure(store_all: dict) -> None:
    """Recompute each stored tile's unsure flag with the rule PR #3 tuned for it (eval/unsure_fg.json). Only the flag
    is stored; the reasons are not (PR #4 keeps result files to numbers and block IDs)."""
    from app.pipeline import unsure_reasons, unsure_reasons_h
    rules = json.loads((REPO_ROOT / "eval" / "unsure_fg.json").read_text())
    for c, st in store_all.items():
        if c not in CONDS or c not in rules:
            continue
        rule = rules[c]["chosen"]
        for r in st.values():
            if "error" in r:
                continue
            lk = r["lookup_top10"][0] if r["lookup_top10"] else [None, None]
            comp = shapes.compose(r["material"], r["shape"])
            if c in ("F", "G"):
                reasons = unsure_reasons(c, r["materials_top3"][0]["confidence"] if r["materials_top3"] else None,
                                         r["shape_confidence"], lk[0], lk[1], r["material"], comp["reason"],
                                         rule={**rule, "t_dist": rule["t_dist"]})
            else:
                gap = r["lookup_top10"][1][1] - r["lookup_top10"][0][1] if len(r["lookup_top10"]) > 1 else None
                reasons = unsure_reasons_h(r["shape_confidence"], gap, comp["reason"], rule=rule, method=c)
            r["unsure"] = bool(reasons)


def report(store_all: dict) -> dict:
    refresh_unsure(store_all)
    de = json.loads((REPO_ROOT / "eval" / "results_de.json").read_text())
    gt = gt_tiles()
    walls = wall_tiles()
    res = {"effort": EFFORT, "conditions": {}, "per_fixture": {}, "walls": {}}
    for c in CONDS:
        st = store_all.get(c, {})
        if not any(tkey(t) in st for t in gt):
            continue
        res["conditions"][c] = score(gt, st)
        res["per_fixture"][c] = {f: score([t for t in gt if t["fixture"] == f], st) for f in (FIX1, FIX2)}
        for w, ts in walls.items():
            if any(tkey(t) in st for t in ts):
                res["walls"].setdefault(w, {})[c] = {"overall": score(ts, st), "per_shape": breakdown(ts, st, "shape"),
                                                     "per_material": breakdown(ts, st, "material")}
    L = ["# Eval results: conditions A-G", "",
         "192 tiles from `fixture_a3_groundtruth_01` and `_02` (96 each), one block face per tile. "
         "A-E are read from `eval/results_de.json` (not rerun). F and G are from `python -m eval.run_fg`, "
         f"both calls at effort `{EFFORT}`. F/G top-3 = the material top 3, each composed with the shape answer. "
         "\"LI\" counts look-identical blocks as correct. Candidate recall: A-E = true block among the options; "
         "F/G = true material among the options. The texture lookups (D, E, F, G) were tuned on fixture 01, so "
         "the fixture 02 column is the fair comparison.", "",
         "| Condition | Top-1 strict | Top-1 LI | Top-3 strict | Top-3 LI | Candidate recall | Fixture 02 top-1 strict | Cost (192 tiles) |",
         "|---|---|---|---|---|---|---|---|"]
    for c in "ABCDE":
        r = de["conditions"][c]; s, li = r["strict"], r["look_identical"]
        f2 = de["per_fixture"][c][FIX2]["strict"]["top1_accuracy"]
        cand = pct(s["candidate_recall"]) if "candidate_recall" in s else "—"
        L.append(f"| {LABELS[c]} | {pct(s['top1_accuracy'])} | {pct(li['top1_accuracy'])} | {pct(s['top3_accuracy'])} "
                 f"| {pct(li['top3_accuracy'])} | {cand} | {pct(f2)} | ${r['cost_usd']:.4f} |")
    for c, r in res["conditions"].items():
        f2 = res["per_fixture"][c][FIX2]["strict"]["top1"]
        L.append(f"| **{LABELS[c]}** | {pct(r['strict']['top1'])} | {pct(r['look_identical']['top1'])} "
                 f"| {pct(r['strict']['top3'])} | {pct(r['look_identical']['top3'])} | {pct(r['candidate_recall'])} "
                 f"| {pct(f2)} | ${r['cost_usd']:.4f} |")
    if res["conditions"]:
        L += ["", "## F, G, H and H2: material and shape, per fixture", "",
              "| Condition | Set | Exact block | Material | Material top-3 | Shape (cube = pillar) | Material in options | Lookup top-10 material recall | Errors |",
              "|---|---|---|---|---|---|---|---|---|"]
        for c in res["conditions"]:
            for f in (FIX1, FIX2):
                r = res["per_fixture"][c][f]
                L.append(f"| {c} | {f[-2:]} | {pct(r['strict']['top1'])} | {pct(r['material'])} | {pct(r['material_top3'])} "
                         f"| {pct(r['shape'])} | {pct(r['candidate_recall'])} | {pct(r['lookup_recall10'])} | {r['errors']} |")
        L += ["", "Every fixture tile shows one face of a block; 14 of the 192 labels are stairs or slabs "
              "(see `eval/PIXEL.md`), the rest are full blocks.", "",
              "Cost column: E's figure is its choosing call only (its first call was shared with A-C and cost "
              "$0.0436 for 192 tiles, `eval/results.json`); F and G include both calls and the prompt-cache writes, "
              "priced when each call was made.", "",
              "## Material from the lookup instead of call 2 (same runs, no extra calls)", "",
              "What the exact-block score would be if the final material were the lookup's top-1 (the lookup ran "
              "inside each pipeline run, with that run's shape answer) instead of call 2's choice. Not a tuned "
              "method; shown because the lookup and the model often disagree.", "",
              "| Condition | 01 exact (call 2 material) | 01 exact (lookup material) | 02 exact (call 2 material) | 02 exact (lookup material) |",
              "|---|---|---|---|---|"]
        for c in [c for c in res["conditions"] if c in ("F", "G")]:
            st = store_all[c]
            row = [c]
            for f in (FIX1, FIX2):
                ts = [t for t in gt if t["fixture"] == f and "error" not in st.get(tkey(t), {"error": 1})]
                own = sum(st[tkey(t)]["block_id"] == t["truth"] for t in ts) / len(ts)
                lk = sum(shapes.compose(st[tkey(t)]["lookup_top10"][0][0], st[tkey(t)]["shape"])["block_id"] == t["truth"]
                         for t in ts) / len(ts)
                res.setdefault("lookup_material_counterfactual", {}).setdefault(c, {})[f] = {"call2": own, "lookup": lk}
                row += [pct(own), pct(lk)]
            L.append("| " + " | ".join(row) + " |")
        L.append("")
        for c in res["conditions"]:
            L += [f"### 20 most common confusions, {c}", "", "| True block | Predicted | Count |", "|---|---|---|"]
            L += [f"| `{x['truth']}` | `{x['predicted']}` | {x['count']} |" for x in res["conditions"][c]["top_confusions"]]
            L.append("")
    if res["walls"] and len(res["walls"]) == len(WALLS):
        # App default rule (set by the user): best exact-block accuracy averaged over the plain and night walls;
        # within 2 cells of the best, the cheaper method wins. Cost = eval average per box on the fixtures.
        avg = {c: sum(res["walls"][w][c]["overall"]["strict"]["top1"] * len(wall_tiles()[w]) for w in WALLS) / len(WALLS)
               for c in CONDS if all(c in res["walls"][w] for w in WALLS)}
        per_box = {c: res["conditions"][c]["cost_usd"] / res["conditions"][c]["n_tiles"] for c in avg}
        top = max(avg.values())
        close = [c for c in avg if top - avg[c] <= 2]
        winner = min(close, key=lambda c: (per_box[c], -avg[c]))
        res["default_rule"] = {"avg_exact_cells": avg, "cost_per_box_usd": per_box, "within_2_cells": close, "winner": winner}
        L += ["## App default (rule: best exact block averaged over the two walls; within 2 cells, the cheaper wins)", "",
              "| Method | Plain exact (cells) | Night exact (cells) | Average (cells of 36) | Cost per box (fixture eval average) |",
              "|---|---|---|---|---|"]
        for c in sorted(avg, key=lambda c: -avg[c]):
            pl = round(res["walls"][WALLS[0]][c]["overall"]["strict"]["top1"] * 36)
            ni = round(res["walls"][WALLS[1]][c]["overall"]["strict"]["top1"] * 36)
            L.append(f"| {c} | {pl} | {ni} | {avg[c]:.1f} | ${per_box[c]:.5f} |")
        L += ["", f"Within 2 cells of the best ({top:.1f}): {', '.join(close)}. **Default: {winner}** (cheapest of those).", ""]
    if res["walls"]:
        L += ["## Shape wall", "", "36 cells per screenshot (`eval/shape_wall_layout.json`).", "",
              "| Screenshot | Model | Material | Shape (cube = pillar) | Exact block | Material top-3 | Errors | Cost |",
              "|---|---|---|---|---|---|---|---|"]
        for w, by in res["walls"].items():
            for c, r in by.items():
                o = r["overall"]
                L.append(f"| {w} | {c} ({MODELS[c]}) | {pct(o['material'])} | {pct(o['shape'])} | {pct(o['strict']['top1'])} "
                         f"| {pct(o['material_top3'])} | {o['errors']} | ${o['cost_usd']:.4f} |")
        for w, by in res["walls"].items():
            for c, r in by.items():
                L += ["", f"### {w}, {c}: per shape", "", "| Shape | Cells | Material | Shape | Exact | Shapes answered |", "|---|---|---|---|---|---|"]
                L += [f"| {g} | {v['n']} | {pct(v['material'])} | {pct(v['shape'])} | {pct(v['exact'])} | "
                      + ", ".join(f"{k} {n}" for k, n in sorted(v["shapes_said"].items(), key=lambda kv: -kv[1])) + " |"
                      for g, v in r["per_shape"].items()]
                L += ["", f"### {w}, {c}: per material", "", "| Material | Cells | Material | Shape | Exact | Material top-3 |", "|---|---|---|---|---|---|"]
                L += [f"| {g} | {v['n']} | {pct(v['material'])} | {pct(v['shape'])} | {pct(v['exact'])} | {pct(v['material_top3'])} |"
                      for g, v in r["per_material"].items()]
        L.append("")
    OUT_MD.write_text("\n".join(L))
    return res


# ---------- main ----------

async def main(cond: str, smoke_only: bool, only: str | None) -> int:
    if cond == "report":
        payload = json.loads(OUT_JSON.read_text())
        res = report(payload["by_condition"])
        payload["summary"] = res
        OUT_JSON.write_text(json.dumps(payload, separators=(",", ":")))
        print(f"Wrote {OUT_MD.relative_to(REPO_ROOT)}")
        return 0
    client = ModelClient()
    model = MODELS[METHOD_OF.get(cond, (cond,))[0]]
    gt = gt_tiles()
    walls = wall_tiles()
    sets = {"fixtures": gt, **walls}
    if only == "fixture01":
        sets = {"fixture01": [t for t in gt if t["fixture"] == FIX1]}
    elif only:
        sets = {k: v for k, v in sets.items() if k == only}
    payload = json.loads(OUT_JSON.read_text()) if OUT_JSON.is_file() else {"by_condition": {}}
    store = payload["by_condition"].setdefault(cond, {})
    print(f"{cond} = {model}, effort {EFFORT}. Sets: " + ", ".join(f"{k} ({len(v)})" for k, v in sets.items()))
    print(client.spend.summary())

    all_tiles = [t for ts in sets.values() for t in ts]
    smoke = smoke_subset(gt) if "fixtures" in sets else all_tiles[::max(1, len(all_tiles) // 10)][:10]
    await run(client, smoke, cond, store)
    payload["by_condition"][cond] = store
    OUT_JSON.write_text(json.dumps(payload, separators=(",", ":")))
    per_tile = sum(store[tkey(t)].get("cost_at_call", 0.0) for t in smoke) / len(smoke)
    # Steady state: tiles whose call 1 read the system-prompt cache (the full run warms it once first).
    warm = [store[tkey(t)]["cost_at_call"] for t in smoke
            if store[tkey(t)].get("usage") and store[tkey(t)]["usage"][0]["cache_read_input_tokens"] > 0]
    steady = sum(warm) / len(warm) if warm else per_tile
    todo = [t for t in all_tiles if tkey(t) not in store]
    projected = steady * len(todo)
    print(f"Smoke tiles: mean ${per_tile:.5f} per tile including cache writes; ${steady:.5f} per tile once the "
          f"prompt cache is warm ({len(warm)} of {len(smoke)} smoke tiles). Projection uses the warm figure plus one cache write.")
    if warm:
        projected += max(0.0, per_tile * len(smoke) - steady * len(smoke)) / max(1, len(smoke) - len(warm))
    errs = sum("error" in store[tkey(t)] for t in smoke)
    spent_model = client.spend.model_usd(model)
    room_model = client.spend.model_ceilings.get(model, float("inf")) - spent_model
    room_total = client.spend.ceiling - client.spend.read()["total_usd"]
    print(f"Smoke test (10 tiles): ${per_tile:.5f} per tile measured, {errs} errors. "
          f"Projected cost for the {len(todo)} remaining tiles: ${projected:.4f}. "
          f"Room left: {model} ${room_model:.4f}, total ${room_total:.4f}.")
    for t in smoke[:3]:
        r = store[tkey(t)]
        print(f"  {t['truth']}: -> {r.get('block_id')} (material {r.get('material')}, shape {r.get('shape')}) {r.get('error', '')}")
    if smoke_only:
        return 0
    if projected > min(room_model, room_total) * 0.9:
        print("STOP: the projected cost does not fit the remaining budget with a 10% margin.")
        return 2
    t0 = time.time()
    await run(client, all_tiles, cond, store)
    payload["by_condition"][cond] = store
    OUT_JSON.write_text(json.dumps(payload, separators=(",", ":")))
    res = report(payload["by_condition"])
    payload["summary"] = res
    OUT_JSON.write_text(json.dumps(payload, separators=(",", ":")))
    print(f"Full run done in {time.time() - t0:.0f}s. {client.spend.summary()}")
    if cond in res["conditions"]:
        r = res["conditions"][cond]
        print(f"{cond}: exact {pct(r['strict']['top1'])}, material {pct(r['material'])}, shape {pct(r['shape'])}, "
              f"fixture 02 exact {pct(res['per_fixture'][cond][FIX2]['strict']['top1'])}, errors {r['errors']}, cost ${r['cost_usd']:.4f}")
    for w, by in res["walls"].items():
        if cond in by:
            o = by[cond]["overall"]
            print(f"{w} {cond}: material {pct(o['material'])}, shape {pct(o['shape'])}, exact {pct(o['strict']['top1'])}, "
                  f"material top-3 {pct(o['material_top3'])}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cond", choices=["F", "G", "H", "H2", "H2all", "report"])
    ap.add_argument("--smoke-only", action="store_true")
    ap.add_argument("--only", help="run one tile set: fixtures, fixture01, shape_wall_plain or shape_wall_night")
    a = ap.parse_args()
    assert set(MODELS.values()) <= set(PRICES), "every eval model needs a price"
    try:
        sys.exit(asyncio.run(main(a.cond, a.smoke_only, a.only)))
    except (ConfigError, BudgetExceeded) as e:
        print(f"STOPPED: {e}")
        sys.exit(1)
