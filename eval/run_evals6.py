"""Item 6 evals (6a-6d): no new model calls. They read the default's stored runs (F with Claude Fable, effort medium,
3 runs per box: samples 0, 1, 2) and vote them exactly as the app does (app/pipeline.vote, the agreement rule).

    python -m eval.run_evals6              # development: the 58 Crimson Hearth boxes
    python -m eval.run_evals6 --set heldout   # the second build, item 7 only

6a Builder simulation: wrong blocks left after the builder follows one of three rules. A check fixes a box only if
   the true block is among the three guesses shown (app/main.py top3_blocks).
6b Accuracy by block family (palette-data block-family.json: the block a shaped block is crafted from; a block in
   no family is its own) and by the game version that added the block (palette-data block-versions.json).
6c Look-alike family flag: flag an answer whose block is in a family with known look-alikes. Report wrong answers
   caught and boxes flagged, alone and combined with the run-disagreement flag.
6d The model's own score against accuracy: the top block's score (material x shape, means over the 3 runs) in 4
   bands.
States (pull request #10): the app's three states (app/states.py) per box, and how many of each were right.

Stored: eval/results/results_evals6.json (numbers and block IDs only) and eval/out/EVALS6.md.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from app import light, pipeline
from app.config import REPO_ROOT
from app.main import top3_blocks
from app.states import LABEL, LIKELY_SCORE, STATES, state_of
from eval.real_sets import build2_boxes, crimson_boxes
from eval.run_real import key

OUT = REPO_ROOT / "eval" / "results" / "results_evals6.json"
REPORT = REPO_ROOT / "eval" / "out" / "EVALS6.md"
PALETTE_DATA = Path("/Users/leland/projects/blocks/packages/palette-data/src/generated")
COND = "F|claude-fable-5-2|light=auto"
SAMPLES = ("", "|s=1", "|s=2")
SOURCES = {"dev": ("results_real.json", "results_heldout.json"), "heldout": ("results_build2.json",)}
SETS = {"dev": crimson_boxes, "heldout": build2_boxes}
TITLE = {"dev": "Development: 58 Crimson Hearth boxes", "heldout": "Held-out: second build"}

# ---------- 6c families ----------
# Given by the user: two look-alike families, matched on the answer's material (substring of the material ID).
GIVEN = {"white wood, quartz, iron": ("pale_oak", "birch", "quartz", "iron"),
         "gray stone": ("tuff", "stone_brick", "andesite", "cobblestone")}
BANDS = ((0.0, 0.25), (0.25, 0.5), (0.5, 0.75), (0.75, 1.01))


def runs_for(set_name: str) -> dict[str, list[dict]]:
    conds = {}
    for f in SOURCES[set_name]:
        p = REPO_ROOT / "eval" / "results" / f
        if p.is_file():
            for s in SAMPLES:
                conds.setdefault(s, {}).update(json.loads(p.read_text())["conditions"].get(COND + s, {}))
    return {k: [conds[s][k] for s in SAMPLES] for k in conds.get("", {}) if all(k in conds[s] for s in SAMPLES)}


def voted(rs: list[dict]) -> dict:
    res = [{"material": r["material"], "shape": r["shape"], "block_id": r["block_id"], "unsure_reasons": [],
            "materials_top3": [{"material": m[0], "confidence": m[1]} for m in r["materials_top3"]],
            "shape_confidence": r["shape_confidence"], "block_luma": r["block_luma"]} for r in rs]
    v = pipeline.vote(res, {"kind": "agreement"})
    v["top3_blocks"] = top3_blocks(v)
    # The page's unsure flag: the runs disagree, or the box is too dark (block_luma < DARK_LUMA).
    v["flag_disagree"] = v["agreement"] < v["votes"] or v["block_luma"] < light.DARK_LUMA
    return v


def family_base() -> dict[str, str]:
    fam = json.loads((PALETTE_DATA / "block-family.json").read_text())["families"]
    return {m["id"]: base for base, ms in fam.items() for m in ms} | {base: base for base in fam}


def versions() -> dict[str, str]:
    d = json.loads((PALETTE_DATA / "block-versions.json").read_text())
    out = {b: v for b, v in d["since"].items()}
    out.update({b: f"{v} (preview)" for b, v in (d.get("preview") or {}).items()})
    return out


def version_label(v: str | None, floor: str) -> str:
    if v is None:
        return "not in the version data"
    return f"{floor} or earlier (oldest version in the data)" if v == floor else v


def texture_groups() -> list[list[str]]:
    return json.loads((REPO_ROOT / "eval" / "same_visible_texture.json").read_text())["groups"]


def confusion_families(boxes: list[dict], answers: dict[str, dict]) -> list[set[str]]:
    """Materials joined when the development default confused one for the other (truth material vs answered
    material, different materials only). Built from the development set: in-sample there."""
    parent: dict[str, str] = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for t in boxes:
        a = answers[key(t)]
        if a["material"] != t["material"]:
            parent[find(a["material"])] = find(t["material"])
    groups = defaultdict(set)
    for x in parent:
        groups[find(x)].add(x)
    return [g for g in groups.values() if len(g) > 1]


def look_alike(block_id: str, material: str, fams: dict) -> list[str]:
    """Which look-alike families the answer is in."""
    out = [name for name, toks in GIVEN.items() if any(tok in material for tok in toks)]
    if fams.get("texture") and any(block_id in g for g in fams["texture"]):
        out.append("same visible texture")
    if fams.get("confusion") and any(material in g for g in fams["confusion"]):
        out.append("development confusion")
    return out


def flag_stats(boxes, answers, flagged) -> dict:
    wrong = [t for t in boxes if answers[key(t)]["block_id"] != t["truth"]]
    return {"n": len(boxes), "flagged": sum(flagged(t) for t in boxes), "wrong": len(wrong),
            "caught": sum(flagged(t) for t in wrong)}


def evaluate(set_name: str) -> dict:
    boxes = SETS[set_name]()
    runs = runs_for(set_name)
    missing = [key(t) for t in boxes if key(t) not in runs]
    if missing:
        raise SystemExit(f"{len(missing)} boxes have no stored default runs ({SOURCES[set_name]}).")
    ans = {key(t): voted(runs[key(t)]) for t in boxes}
    n = len(boxes)
    right = lambda t: ans[key(t)]["block_id"] == t["truth"]
    in3 = lambda t: any(c["block_id"] == t["truth"] for c in ans[key(t)]["top3_blocks"])
    out = {"set": set_name, "n": n, "exact": sum(right(t) for t in boxes)}
    # 6a
    out["builder"] = {
        "accept_all": sum(not right(t) for t in boxes),
        "check_flagged": sum((not right(t)) and not (ans[key(t)]["flag_disagree"] and in3(t)) for t in boxes),
        "check_all": sum(not in3(t) for t in boxes),
        "flagged": sum(ans[key(t)]["flag_disagree"] for t in boxes),
    }
    # 6b
    base = family_base()
    ver, floor = versions(), json.loads((PALETTE_DATA / "block-versions.json").read_text())["filterVersions"][0]
    by_fam, by_ver = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    for t in boxes:
        f = base.get(t["truth"], t["truth"])
        by_fam[f][0] += 1
        by_fam[f][1] += right(t)
        v = version_label(ver.get(t["truth"]), floor)
        by_ver[v][0] += 1
        by_ver[v][1] += right(t)
    out["by_family"] = {k: {"n": v[0], "right": v[1]} for k, v in sorted(by_fam.items(), key=lambda x: (-x[1][0], x[0]))}
    out["by_version"] = {k: {"n": v[0], "right": v[1]} for k, v in sorted(by_ver.items())}
    # 6c: families. The confusion families always come from the development set.
    dev_boxes = SETS["dev"]()
    dev_runs = runs if set_name == "dev" else runs_for("dev")
    dev_ans = ans if set_name == "dev" else {key(t): voted(dev_runs[key(t)]) for t in dev_boxes}
    conf = confusion_families(dev_boxes, dev_ans)
    variants = {"given families": {}, "given + same visible texture": {"texture": texture_groups()},
                "given + same visible texture + development confusions": {"texture": texture_groups(), "confusion": conf}}
    out["confusion_families"] = [sorted(g) for g in conf]
    out["flags"] = {"run disagreement (the app's flag)": flag_stats(boxes, ans, lambda t: ans[key(t)]["flag_disagree"])}
    for name, fams in variants.items():
        la = lambda t, fams=fams: bool(look_alike(ans[key(t)]["block_id"], ans[key(t)]["material"], fams))
        out["flags"][f"look-alike: {name}"] = flag_stats(boxes, ans, la)
        out["flags"][f"look-alike: {name} OR run disagreement"] = flag_stats(
            boxes, ans, lambda t, la=la: la(t) or ans[key(t)]["flag_disagree"])
    # 6d
    bands = []
    for lo, hi in BANDS:
        sel = [t for t in boxes if lo <= (ans[key(t)]["top3_blocks"][0]["confidence"] or 0.0) < hi]
        bands.append({"band": f"{lo:.2f}-{min(hi, 1.0):.2f}", "n": len(sel), "right": sum(right(t) for t in sel)})
    out["score_bands"] = bands
    st = {t_key: state_of(a["top3_blocks"][0]["confidence"], a["agreement"], a["votes"], a["block_luma"] < light.DARK_LUMA)
          for t_key, a in ((key(t), ans[key(t)]) for t in boxes)}
    out["states"] = {s: {"n": sum(st[key(t)] == s for t in boxes), "right": sum(st[key(t)] == s and right(t) for t in boxes)}
                     for s in STATES}
    out["per_box"] = [{"box": key(t), "answer": ans[key(t)]["block_id"], "top3": [c["block_id"] for c in ans[key(t)]["top3_blocks"]],
                       "agreement": ans[key(t)]["agreement"], "state": st[key(t)],
                       "score": ans[key(t)]["top3_blocks"][0]["confidence"]} for t in boxes]
    return out


def pct(a: int, n: int) -> str:
    return f"{a} of {n} ({100 * a / n:.0f}%)" if n else "–"


def report(res: dict) -> list[str]:
    n, b = res["n"], res["builder"]
    L = [f"## {TITLE[res['set']]} ({n} boxes{', held-out' if res['set'] == 'heldout' else ''})", "",
         f"The default (F, Claude Fable, 3 runs, majority) gets **{pct(res['exact'], n)}** exactly right.", "",
         "### 6a Builder simulation: wrong blocks left", "",
         "A check fixes a box only if the true block is among the three guesses shown.", "",
         "| Builder rule | Wrong blocks left |", "|---|---|",
         f"| Accepts every first guess | {b['accept_all']} of {n} |",
         f"| Checks only flagged boxes ({b['flagged']} flagged) | {b['check_flagged']} of {n} |",
         f"| Checks all three guesses on every box | {b['check_all']} of {n} |", "",
         "### 6b Accuracy by block family and by game version", "",
         "Family = the block a shaped block is crafted from (palette-data block-family.json); a block in no family "
         "is its own. Exact answers of the default.", "", "| Family | Boxes | Right |", "|---|---|---|"]
    L += [f"| `{k}` | {v['n']} | {v['right']} |" for k, v in res["by_family"].items()]
    L += ["", "| Version that added the block | Boxes | Right |", "|---|---|---|"]
    L += [f"| {k} | {v['n']} | {pct(v['right'], v['n'])} |" for k, v in res["by_version"].items()]
    L += ["", "The version data (palette-data block-versions.json) starts at its oldest ingested version: every block "
          "present then reads as that version, whether it arrived in 1.0 or 1.21. So it can only separate blocks "
          "added in the newest versions from everything older.", "",
          "### 6c Look-alike family flag", "",
          "Given families: " + "; ".join(f"{k} ({', '.join(v)})" for k, v in GIVEN.items()) + ". Same visible "
          "texture = eval/same_visible_texture.json groups (the answer's block is in one). Development confusions = "
          "materials the default confused on the development set, joined: "
          + "; ".join("{" + ", ".join(g) + "}" for g in res["confusion_families"]) + ".", "",
          "| Flag | Boxes flagged | Wrong answers caught |", "|---|---|---|"]
    L += [f"| {k} | {pct(v['flagged'], v['n'])} | {pct(v['caught'], v['wrong'])} |" for k, v in res["flags"].items()]
    if res["set"] == "dev":
        L += ["", "The development-confusion families are built from these same boxes, so their row is in-sample here "
              "(it catches what it was built from); the held-out run is the fair test."]
    L += ["", "### 6d The model's own score against accuracy", "",
          "Top block's score = material score x shape score, each the mean over the 3 runs.", "",
          "| Score band | Boxes | Right |", "|---|---|---|"]
    L += [f"| {x['band']} | {x['n']} | {pct(x['right'], x['n'])} |" for x in res["score_bands"]]
    if "states" in res:
        L += ["", "### States shown in the app", "", STATES_NOTE, "", "| State | Boxes | Right |", "|---|---|---|"]
        L += [f"| {LABEL[k]} | {v['n']} | {pct(v['right'], v['n'])} |" for k, v in res["states"].items()]
    return L + [""]


STATES_NOTE = (f"Likely right = top score {LIKELY_SCORE} or higher and the 3 runs agree; Unsure = the runs disagree "
               "or the box is too dark; Check this = everything else (app/states.py). The 0.75 band was fixed in pull "
               "request #9 before its runs were looked at; the states were built afterwards, on these same boxes, "
               "after seeing that band right on 26 of 26. So this table describes the stored runs; it is not a fresh "
               "test of the rule.")


def main(set_name: str) -> None:
    payload = json.loads(OUT.read_text()) if OUT.is_file() else {}
    payload[set_name] = evaluate(set_name)
    OUT.write_text(json.dumps(payload, indent=0))
    lines = ["# Item 6 evals: builder simulation, family and version, look-alike flag, model score", "",
             "Generated by `python -m eval.run_evals6` from stored runs; no model calls.", ""]
    for s in ("heldout", "dev"):
        if s in payload:
            lines += report(payload[s])
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text("\n".join(lines))
    print("\n".join(report(payload[set_name])) if set_name == "dev" else f"Wrote {REPORT.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="dev", choices=["dev", "heldout"])
    main(ap.parse_args().set)
