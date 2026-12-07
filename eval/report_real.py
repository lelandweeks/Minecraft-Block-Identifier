"""Reports for the real-build development set (PR #5), from eval/results/results_real.json (no API calls):
eval/out/REAL_DEV.md. Called by `python -m eval.run_real report`.

Item 2: each single change against the baseline (F with Sonnet as merged).
Item 3: the changes that gained at least 2 boxes on exact, combined, with Sonnet, Opus and Fable.
Item 4: the best item-3 configuration run 3 times (samples 0, 1, 2), majority material and majority shape.
Item 6: default = best exact among configurations under $0.25 per box; within 1 box the cheaper.
"""
from __future__ import annotations

import json

from app.config import REPO_ROOT
from app.pipeline import vote
from eval.real_sets import dev_boxes
from eval.common import pct
from eval.run_real import DEFAULTS, OUT, SHORT, cond_key, key, label, palette_cost, parse_key, right, score

OUT_MD = REPO_ROOT / "eval" / "out" / "REAL_DEV.md"
BASE = cond_key("F", "claude-sonnet-5-5")
SINGLE = (("a. effort high", {"eff": "high"}), ("b. palette pass", {"pal": 1}),
          ("c. whole-screenshot context in the shape call", {"ctx": 1}), ("d. 20 material options", {"opt": 20}),
          ("e. lookup shape filter (item 1)", {"flt": 1}))
MODELS3 = ("claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2")
GAIN_MIN = 2
VOTES = 3
COST_MAX = 0.25
AGREEMENT_RULE = {"kind": "agreement"}   # the user's flag for the voted default: not all runs agree on material + shape


def load() -> dict:
    return json.loads(OUT["dev"].read_text())


def complete(payload: dict, k: str, ts: list[dict]) -> bool:
    return k in payload["conditions"] and all(key(t) in payload["conditions"][k] for t in ts)


def sc(payload: dict, k: str, ts: list[dict]) -> dict:
    return score(ts, payload["conditions"][k], palette_cost(payload, k, ts))


def combo(payload: dict, ts: list[dict]) -> dict | None:
    """Settings of every single change that gained >= GAIN_MIN boxes on exact over the baseline (None until all
    single-change runs are complete)."""
    if not all(complete(payload, cond_key("F", "claude-sonnet-5-5", **ch), ts) for _, ch in SINGLE):
        return None
    base = sc(payload, BASE, ts)["n_exact"]
    out = {}
    for _, ch in SINGLE:
        if sc(payload, cond_key("F", "claude-sonnet-5-5", **ch), ts)["n_exact"] - base >= GAIN_MIN:
            out.update(ch)
    return out


def voted_store(payload: dict, k0: str, ts: list[dict], n: int = VOTES) -> tuple[dict, float] | None:
    """{box key: voted record} and the cost of all runs (palette once), if samples 0..n-1 are complete."""
    c = parse_key(k0)
    ks = [cond_key(c["method"], c["model"], c["light"], **{**{x: c[x] for x in DEFAULTS}, "s": i}) for i in range(n)]
    if not all(complete(payload, k, ts) for k in ks):
        return None
    out = {}
    for t in ts:
        runs = [payload["conditions"][k][key(t)] for k in ks]
        if any("error" in r for r in runs):
            ok = [r for r in runs if "error" not in r]
            if not ok:
                out[key(t)] = {"error": "all runs failed", "cost_at_call": 0.0}
                continue
            runs = ok
        recs = [{"material": r["material"], "shape": r["shape"], "block_id": r["block_id"],
                 "materials_top3": [{"material": m[0], "confidence": m[1]} for m in r["materials_top3"]],
                 "shape_confidence": r["shape_confidence"], "unsure_reasons": []} for r in runs]
        v = vote(recs, AGREEMENT_RULE)
        out[key(t)] = {"block_id": v["block_id"], "material": v["material"], "shape": v["shape"],
                       "materials_top3": [[m["material"], m["confidence"], None] for m in v["materials_top3"]],
                       "shape_confidence": v["shape_confidence"], "agreement": v["agreement"],
                       "block_agreement": v["block_agreement"], "votes": len(runs),
                       "run_blocks": [r["block_id"] for r in runs], "unsure": v["unsure"],
                       "material_call": True, "cost_at_call": sum(r.get("cost_at_call", 0.0) for r in runs)}
    return out, palette_cost(payload, k0, ts)


def agreement_counts(ts: list[dict], vs: dict, field: str = "agreement") -> dict:
    out = {}
    for a, lbl in ((3, "3 of 3"), (2, "2 of 3"), (1, "all different")):
        sel = [t for t in ts if vs[key(t)].get(field) == a]
        out[lbl] = {"boxes": len(sel), "right": sum(right(t, vs[key(t)]) for t in sel)}
    return out


def agreement_text(ts: list[dict], vs: dict, field: str, what: str) -> str:
    c = agreement_counts(ts, vs, field)
    return f"Agreement on {what}: " + ", ".join(
        f"{lbl} {v['boxes']} boxes ({v['right']} right, {v['boxes'] - v['right']} wrong)" for lbl, v in c.items()) + "."


def flag_text(ts: list[dict], vs: dict) -> str:
    wrong = [t for t in ts if not right(t, vs[key(t)])]
    flagged = [t for t in ts if vs[key(t)].get("unsure") or "error" in vs[key(t)]]
    caught = [t for t in wrong if t in flagged]
    return (f"Agreement flag (flagged when the 3 runs do not all agree on material and shape): {len(flagged)} of "
            f"{len(ts)} boxes flagged, {len(caught)} of {len(wrong)} wrong answers caught.")


def best_of(payload: dict, keys: list[str], ts: list[dict]) -> str | None:
    rows = {k: sc(payload, k, ts) for k in keys if complete(payload, k, ts)}
    if not rows:
        return None
    return min(rows, key=lambda k: (-rows[k]["n_exact"], rows[k]["cost_per_box"]))


def candidates(payload: dict, ts: list[dict]) -> dict[str, dict]:
    """Every complete single-run configuration on all 27 boxes (auto-exposure, sample 0) and every vote."""
    out = {}
    for k in payload["conditions"]:
        c = parse_key(k)
        if c["light"] == "auto" and c["s"] == 0 and complete(payload, k, ts):
            out[k] = sc(payload, k, ts)
            v = voted_store(payload, k, ts)
            if v:
                out[f"vote{VOTES}:{k}"] = score(ts, v[0], v[1])
    return out


def name(k: str) -> str:
    return f"{label(k.split(':', 1)[1])}, vote of {VOTES}" if k.startswith("vote") else label(k)


def default_rule(cands: dict[str, dict]) -> dict | None:
    """Best exact among configurations under COST_MAX per box; within 1 box of the best, the cheaper."""
    ok = {k: v for k, v in cands.items() if v["cost_per_box"] < COST_MAX}
    if not ok:
        return None
    best = max(v["n_exact"] for v in ok.values())
    close = [k for k, v in ok.items() if best - v["n_exact"] <= 1]
    winner = min(close, key=lambda k: (ok[k]["cost_per_box"], -ok[k]["n_exact"]))
    return {"best_exact": best, "within_1_box": close, "winner": winner,
            "excluded_over_cost": [k for k in cands if k not in ok]}


def row(nm: str, r: dict, base: dict | None = None) -> str:
    d = "" if base is None else f" | {r['n_exact'] - base['n_exact']:+d}"
    return (f"| {nm} | {pct(r['material'])} | {pct(r['material_top3'])} | {pct(r['shape'])} | "
            f"**{pct(r['exact'])}** ({r['n_exact']}){d} | {r['errors']} | ${r['cost_per_box']:.4f} |")


HEAD = "| Configuration | Material | Material top 3 | Shape | Exact |{} Errors | Cost per box |"


def cell(t: dict, r: dict) -> str:
    return "error" if "error" in r else ("✓" if right(t, r) else f"✗ {r['block_id']}")


def write() -> dict:
    payload = load()
    ts = dev_boxes()
    n = len(ts)
    shots = sorted({t["fixture"] for t in ts})
    sname = {f: f"S{i + 1}" for i, f in enumerate(shots)}
    L = ["# Real build, development set (PR #5)", "",
         f"**{n} boxes on {len(shots)} Crimson Hearth screenshots, labelled on `/score`. Every choice in PR #5 was made "
         f"on these boxes, so the numbers here are optimistic; the held-out result is in eval/out/HELDOUT.md. A small "
         f"sample: one box is {100 / n:.1f} points. One run per configuration (votes: 3).**", "",
         "Generated by `python -m eval.run_real report` (no API calls). All: method F (call 1 shape + 3 guesses, "
         "texture lookup, call 2 material), foreground mask, auto-exposure, shape examples. Cost per box = what the "
         "calls cost when made, the palette pass (one call per screenshot) spread over the boxes.", ""]
    res: dict = {"n": n}
    # ---- item 2 ----
    if complete(payload, BASE, ts):
        base = sc(payload, BASE, ts)
        L += ["## Single changes (item 2)", "", f"Baseline: F with Claude Sonnet as merged (effort medium, 13 options). "
              "Each change alone; Δ = exact-block boxes gained over the baseline.", "",
              HEAD.format(" Δ |"), "|---|---|---|---|---|---|---|---|", row("baseline: " + label(BASE), base, base)]
        res["single"] = {"baseline": base}
        for nm, ch in SINGLE:
            k = cond_key("F", "claude-sonnet-5-5", **ch)
            if complete(payload, k, ts):
                r = sc(payload, k, ts)
                res["single"][nm] = r
                L.append(row(nm, r, base))
        L.append("")
        cb = combo(payload, ts)
        if cb is not None:
            res["combo"] = cb
            L += [f"Changes that gained at least {GAIN_MIN} boxes: "
                  + (", ".join(nm for nm, ch in SINGLE if set(ch.items()) <= set(cb.items())) or "none") + ".", ""]
    # ---- item 3 ----
    cb = res.get("combo")
    if cb is not None:
        ks = [cond_key("F", m, **cb) for m in MODELS3]
        done = [k for k in ks if complete(payload, k, ts)]
        missing = [k for k in ks if k not in done]
        if done:
            L += ["## Models with the combination (item 3)", "",
                  "Combination: " + (label(ks[0]).split(", ", 1)[1] if ", " in label(ks[0]) else "no change (baseline)")
                  + "." + (" With no change combined, the Sonnet row is the baseline run of item 2 and the Opus row "
                           "is PR #4's Opus run of the same configuration (identical requests, answered from the disk "
                           "cache: no new calls, one run each). Fable is new." if not cb else ""),
                  "", HEAD.format(""), "|---|---|---|---|---|---|---|"]
            res["models"] = {}
            for k in done:
                r = sc(payload, k, ts)
                res["models"][k] = r
                L.append(row(label(k), r))
            for k in missing:
                L.append(f"| {label(k)} | not run | | | | | |")
            L += ["", "### Per box", "", "| Box | True block | " + " | ".join(SHORT[parse_key(k)["model"]] for k in done)
                  + " |", "|---|---|" + "---|" * len(done)]
            for t in ts:
                L.append(f"| {sname[t['fixture']]} #{t['id']} | {t['truth']} | "
                         + " | ".join(cell(t, payload["conditions"][k][key(t)]) for k in done) + " |")
            L.append("")
            best = best_of(payload, done, ts)
            res["best3"] = best
            L += [f"Best: **{label(best)}** (most exact, then cheaper).", ""]
    # ---- item 4 ----
    best = res.get("best3")
    if best:
        v = voted_store(payload, best, ts)
        if v:
            vs, pc = v
            single = sc(payload, best, ts)
            vr = score(ts, vs, pc)
            res["vote"] = {"single": single, "vote": vr}
            L += ["## Vote of 3 (item 4)", "", f"{label(best)}, asked 3 times per box (the same requests, independent "
                  "answers; the palette is asked once). Majority material and majority shape; when all three differ, "
                  "the first run's.", "", HEAD.format(""), "|---|---|---|---|---|---|---|",
                  row("single run (run 1)", single), row("vote of 3", vr)]
            for i in (1, 2):
                c = parse_key(best)
                ki = cond_key(c["method"], c["model"], c["light"], **{**{x: c[x] for x in DEFAULTS}, "s": i})
                L.append(row(f"single run (run {i + 1})", sc(payload, ki, ts)))
            res["vote"]["agreement"] = agreement_counts(ts, vs)
            L += ["", agreement_text(ts, vs, "block_agreement", "the final block ID (as first reported in item 4)"),
                  "", agreement_text(ts, vs, "agreement", "both material and shape (the user's flag for the voted "
                                     "default, decided after item 6 and before the held-out test)"), "",
                  flag_text(ts, vs), "",
                  "| Box | True block | Run 1 | Run 2 | Run 3 | Vote | Agreement (material and shape) |",
                  "|---|---|---|---|---|---|---|"]
            for t in ts:
                r = vs[key(t)]
                if "error" in r:
                    L.append(f"| {sname[t['fixture']]} #{t['id']} | {t['truth']} | error | | | | |")
                    continue
                runs = r["run_blocks"]
                L.append(f"| {sname[t['fixture']]} #{t['id']} | {t['truth']} | " + " | ".join(
                    ("✓" if b == t["truth"] else f"✗ {b}") for b in runs) + f" | {cell(t, r)} | "
                    + {3: "3 of 3", 2: "2 of 3", 1: "all different"}.get(r["agreement"], "?") + " |")
            L.append("")
    # ---- item 6 ----
    cands = candidates(payload, ts)
    rule = default_rule(cands)
    if rule:
        res["default_rule"] = rule
        L += ["## Every configuration and the default (item 6)", "",
              f"Rule (set by the user): best exact block on these {n} boxes among configurations costing under "
              f"${COST_MAX:.2f} per box; within 1 box of the best, the cheaper.", "",
              HEAD.format(""), "|---|---|---|---|---|---|---|"]
        for k in sorted(cands, key=lambda k: (-cands[k]["n_exact"], cands[k]["cost_per_box"])):
            mark = " **(default)**" if k == rule["winner"] else (" (over the cost limit)" if k in rule["excluded_over_cost"] else "")
            L.append(row(name(k) + mark, cands[k]))
        L += ["", f"Best under the limit: {rule['best_exact']} of {n}. Within 1 box: "
              + "; ".join(name(k) for k in rule["within_1_box"]) + f". **Default: {name(rule['winner'])}.**", "",
              "Then, before the held-out test, the user changed the default to the vote of 3 (`APP_VOTES=3`) with "
              "the agreement flag: unsure exactly when the 3 runs do not all agree on both material and shape "
              "(item 4's numbers above); the confidence-based rule of item 5 is not used for it.", ""]
    OUT_MD.parent.mkdir(exist_ok=True)
    OUT_MD.write_text("\n".join(L))
    payload["summary_pr5"] = res
    OUT["dev"].write_text(json.dumps(payload, separators=(",", ":")))
    print(f"Wrote {OUT_MD.relative_to(REPO_ROOT)}")
    return res


if __name__ == "__main__":
    write()
