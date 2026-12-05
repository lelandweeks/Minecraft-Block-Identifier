"""Data for the /evals page, read from the committed result files at request time (no model calls).

charts(): the five charts (model comparison, development against held-out, learning curve, flag comparison, builder
simulation). Every chart carries its box count and whether its set is held-out.
reports(): every eval report (eval/*.md), newest first by the date of the last commit that touched it.
"""
from __future__ import annotations

import json
import subprocess
import time

from app.config import REPO_ROOT

EVAL = REPO_ROOT / "eval"
SHORT = {"claude-haiku-5-5": "Haiku", "claude-sonnet-5-5": "Sonnet", "claude-opus-5-5": "Opus", "claude-fable-5-2": "Fable"}


def _load(name: str) -> dict:
    p = EVAL / name
    return json.loads(p.read_text()) if p.is_file() else {}


def model_comparison() -> dict:
    """PR #5's 27 development boxes: every model that ran on all of them, method F, one run (s = 0)."""
    from eval.run_real import score
    conds = _load("results_real.json").get("conditions", {})
    ts = pr5_dev()
    bars = []
    for model in ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2"):
        store = conds.get(f"F|{model}|light=auto")
        if store and all(_has(store, t) for t in ts):
            r = score(ts, store)
            bars.append({"label": f"F, {SHORT[model]}", "right": r["n_exact"], "n": r["n"],
                         "cost_per_box": round(r["cost_per_box"], 4)})
    return {"id": "models", "kind": "bars", "title": "Model comparison: exact block, one run per box",
            "n_boxes": len(ts), "held_out": False,
            "note": "PR #5's 27 development boxes (4 Crimson Hearth screenshots), the only set every model ran on. "
                    "Not held-out: the models were chosen on these boxes.", "bars": bars}


def _has(store: dict, t: dict) -> bool:
    from eval.run_real import key
    return key(t) in store


def dev_vs_heldout() -> dict:
    """The default (3 runs, voted) on its development boxes against held-out boxes, for each round that had both."""
    from eval.run_evals6 import runs_for, voted
    from eval.run_real import key
    groups = []
    ev6 = _load("results_evals6.json")
    # PR #5: 27 development, 31 held-out (both Crimson Hearth); both now used.
    runs = runs_for("dev")
    for label, ts, held in (("PR #5 development", pr5_dev(), False), ("PR #5 held-out", heldout_boxes_crimson(), True)):
        right = sum(voted(runs[key(t)])["block_id"] == t["truth"] for t in ts if key(t) in runs)
        groups.append({"label": label, "right": right, "n": len(ts), "held_out": held})
    if "dev" in ev6:
        groups.append({"label": "PR #9 development (58 Crimson Hearth)", "right": ev6["dev"]["exact"],
                       "n": ev6["dev"]["n"], "held_out": False})
    if "heldout" in ev6:
        groups.append({"label": "PR #9 held-out (second build)", "right": ev6["heldout"]["exact"],
                       "n": ev6["heldout"]["n"], "held_out": True})
    return {"id": "devheld", "kind": "bars", "title": "Development against held-out: the default, exact block",
            "n_boxes": sum(g["n"] for g in groups), "held_out": "mixed",
            "note": "F with Claude Fable, 3 runs per box, majority answer, memory off. Each bar says whether its "
                    "boxes were held-out when it was measured. PR #9's development set is PR #5's two sets together.",
            "bars": groups}


def pr5_dev() -> list[dict]:
    """PR #5's 27 development boxes, read from the Crimson Hearth label files only."""
    from eval.real_sets import DEV_IDS, crimson_boxes
    return [t for t in crimson_boxes() if (t["fixture"], t["id"]) in DEV_IDS]


def heldout_boxes_crimson() -> list[dict]:
    from eval.real_sets import CRIMSON_FIXTURES, DEV_FIXTURES, crimson_boxes
    return [t for t in crimson_boxes() if t["fixture"] in CRIMSON_FIXTURES and t["fixture"] not in DEV_FIXTURES]


def learning() -> list[dict]:
    from app import memory as pmemory
    from eval.run_learning import SETS, cond_key, curve
    payload = _load("results_learning.json")
    cond = cond_key(pmemory.N_EXAMPLES, pmemory.DEFAULT_WORDING)
    out = []
    for s, title in (("dev", "development, 58 Crimson Hearth boxes"), ("heldout", "held-out, second build")):
        store = payload.get(s)
        if not store or cond not in store.get("runs", {}):
            continue
        ts = SETS[s]()
        lines = []
        for seed_key, by_k in store["runs"][cond].items():
            seed = int(seed_key.split("=")[1])
            ks = sorted([0] + [int(x.split("=")[1]) for x in by_k])
            rows = curve(store, ts, cond, seed, ks)
            lines.append({"label": f"memory on, ordering {seed}",
                          "points": [{"k": r["k"], "right": r["all"]["exact"], "n": r["n"]} for r in rows]})
            lines.append({"label": f"memory off, same boxes, ordering {seed}", "dashed": True,
                          "points": [{"k": r["k"], "right": r["all_k0"]["exact"], "n": r["n"]} for r in rows]})
            lines.append({"label": f"no-model baseline, ordering {seed}", "dotted": True,
                          "points": [{"k": r["k"], "right": r["baseline"], "n": r["n"]} for r in rows if r["k"]]})
        out.append({"id": f"learning_{s}", "kind": "lines", "title": f"Learning curve: {title}",
                    "n_boxes": len(ts), "held_out": s == "heldout",
                    "note": f"F with Claude Fable, one run per box, memory {pmemory.N_EXAMPLES} examples, wording "
                            f"{pmemory.DEFAULT_WORDING}. The first k labels are revealed as confirmed blocks; the "
                            "y axis is exact on the remaining boxes." + (
                                " The example count and wording were chosen on this set." if s == "dev" else ""),
                    "lines": lines})
    return out


def flags_and_builder() -> list[dict]:
    ev6 = _load("results_evals6.json")
    out = []
    for s, title in (("heldout", "held-out, second build"), ("dev", "development, 58 Crimson Hearth boxes")):
        if s not in ev6:
            continue
        r = ev6[s]
        out.append({"id": f"flags_{s}", "kind": "pairs", "title": f"Flag comparison: {title}",
                    "n_boxes": r["n"], "held_out": s == "heldout",
                    "note": "For each flag: share of boxes flagged, and share of wrong answers it catches."
                            + (" The development-confusion families were built from these boxes (in-sample)."
                               if s == "dev" else ""),
                    "series": ["boxes flagged", "wrong answers caught"],
                    "rows": [{"label": k, "values": [[v["flagged"], v["n"]], [v["caught"], v["wrong"]]]}
                             for k, v in r["flags"].items()]})
        b = r["builder"]
        out.append({"id": f"builder_{s}", "kind": "bars", "title": f"Builder simulation: wrong blocks left, {title}",
                    "n_boxes": r["n"], "held_out": s == "heldout", "lower_is_better": True,
                    "note": "A check fixes a box only if the true block is among the three guesses shown.",
                    "bars": [{"label": "accepts every first guess", "right": b["accept_all"], "n": r["n"]},
                             {"label": f"checks only flagged boxes ({b['flagged']})", "right": b["check_flagged"],
                              "n": r["n"]},
                             {"label": "checks all three guesses on every box", "right": b["check_all"], "n": r["n"]}]})
    return out


def charts() -> list[dict]:
    out = []
    for f in (model_comparison, dev_vs_heldout):
        try:
            out.append(f())
        except (SystemExit, KeyError, FileNotFoundError) as e:   # a result file is missing on this machine
            out.append({"id": f.__name__, "kind": "missing", "title": f.__name__, "note": str(e)})
    out += learning() + flags_and_builder()
    return out


def _commit_time(path) -> int:
    try:
        t = subprocess.run(["git", "log", "-1", "--format=%ct", "--", str(path)], cwd=REPO_ROOT, capture_output=True,
                           text=True, timeout=10).stdout.strip()
        return int(t) if t else int(time.time())
    except (OSError, ValueError, subprocess.SubprocessError):
        return int(path.stat().st_mtime)


def reports() -> list[dict]:
    out = []
    for p in EVAL.glob("*.md"):
        t = _commit_time(p)
        out.append({"name": p.name, "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(t)), "t": t,
                    "markdown": p.read_text()})
    out.sort(key=lambda r: (-r["t"], r["name"]))
    return out


def heldout_learning() -> dict | None:
    """Held-out learning curve summed over its orderings, per k: memory on and off on the same boxes, the split, and
    the no-model baseline."""
    from app import memory as pmemory
    from eval.run_learning import SETS, cond_key, curve
    store = _load("results_learning.json").get("heldout")
    cond = cond_key(pmemory.N_EXAMPLES, pmemory.DEFAULT_WORDING)
    if not store or cond not in store.get("runs", {}):
        return None
    ts = SETS["heldout"]()
    by_k: dict[int, dict] = {}
    seeds = sorted(int(s.split("=")[1]) for s in store["runs"][cond])
    for seed in seeds:
        ks = sorted(int(x.split("=")[1]) for x in store["runs"][cond][f"seed={seed}"])
        for r in curve(store, ts, cond, seed, ks):
            a = by_k.setdefault(r["k"], {"n": 0, "on": 0, "off": 0, "base": 0, "seen_n": 0, "seen_on": 0, "seen_off": 0,
                                         "unseen_n": 0, "unseen_on": 0, "unseen_off": 0})
            a["n"] += r["n"]; a["on"] += r["all"]["exact"]; a["off"] += r["all_k0"]["exact"]; a["base"] += r["baseline"]
            for s in ("seen", "unseen"):
                a[f"{s}_n"] += r[s]["n"]; a[f"{s}_on"] += r[s]["exact"]; a[f"{s}_off"] += r[f"{s}_k0"]["exact"]
    return {"orderings": seeds, "by_k": by_k, "n_boxes": len(ts)}


def lead() -> str:
    """The held-out headline for the top of /evals (empty until item 7 has run)."""
    ev6 = _load("results_evals6.json").get("heldout")
    hl = heldout_learning()
    if not ev6:
        return ""
    n, b = ev6["n"], ev6["builder"]
    h = (f"<h2>Held-out: second build, {n} boxes on 5 screenshots</h2><p>A cherry blossom house, labelled on /score while "
         "PR #9 was built and scored once, after every choice was frozen. "
         f"<strong>The default (F, Claude Fable, 3 runs, memory off) got {ev6['exact']} of {n} exactly right "
         f"({100 * ev6['exact'] / n:.1f}%).</strong> Builder simulation: {b['accept_all']} wrong blocks left accepting every "
         f"first guess, {b['check_flagged']} checking the {b['flagged']} flagged boxes, {b['check_all']} checking all three "
         "guesses.</p>")
    if hl:
        rows = "".join(f"<li>k = {k}: memory on {v['on']} of {v['n']}, off {v['off']} of {v['n']}; no-model baseline "
                       f"{v['base']} of {v['n']}</li>" for k, v in sorted(hl["by_k"].items()) if k)
        on = sum(v["on"] for k, v in hl["by_k"].items() if k)
        off = sum(v["off"] for k, v in hl["by_k"].items() if k)
        tot = sum(v["n"] for k, v in hl["by_k"].items() if k)
        sk = lambda f: sum(v[f] for k, v in hl["by_k"].items() if k)
        h += (f"<p>Learning from confirmed blocks, one run per box, {len(hl['orderings'])} orderings summed (exact on the "
              f"remaining boxes, memory off on the same boxes): <strong>{on} of {tot} with memory, {off} of {tot} without"
              f"</strong>. Block type already confirmed: {sk('seen_on')} of {sk('seen_n')} with memory, {sk('seen_off')} "
              f"without. Not yet confirmed: {sk('unseen_on')} of {sk('unseen_n')} with memory, {sk('unseen_off')} without."
              f"</p><ul>{rows}</ul>")
    return h
