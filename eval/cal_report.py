"""Report for eval/cal_explore.py (no API calls): eval/results/results_cal_explore.json against the uncalibrated single runs."""
import json
from eval import run_real as rr
from eval.real_sets import dev_boxes, heldout_boxes
from eval.common import pct
from PIL import Image

from app import light


def main() -> None:
    X = json.loads((rr.REPO_ROOT / "eval" / "results" / "results_cal_explore.json").read_text())
    COND = rr.cond_key("F", "claude-fable-5-2", "cal"); AUTO = rr.cond_key("F", "claude-fable-5-2", "auto")
    cal = X["conditions"][COND]
    auto = {**json.loads((rr.REPO_ROOT / "eval" / "results" / "results_real.json").read_text())["conditions"][AUTO],
            **json.loads((rr.REPO_ROOT / "eval" / "results" / "results_heldout.json").read_text())["conditions"][AUTO]}
    cb = X["calibration_boxes"]
    sets = {"development": dev_boxes(), "held-out": heldout_boxes()}
    def scored(ts): return [t for t in ts if not (t["fixture"] in cb and cb[t["fixture"]]["id"] == t["id"])]
    def m(t, r, what):
        if "error" in r: return False
        return {"material": r["material"] == t["material"], "shape": r["shape"] == t["shape"], "exact": r["block_id"] == t["truth"]}[what]
    shots = sorted({t["fixture"] for ts in sets.values() for t in ts})
    sname = {f: ("D" if any(t["fixture"] == f for t in sets["development"]) else "H") + f.split("_at_")[1].replace("_AM", "") for f in shots}
    L = ["# Calibration with Claude Fable: exploratory (not a held-out result)", "",
         "**Exploratory.** Both the 27 development boxes and the 31 held-out boxes had been used before this run (the held-out "
         "boxes in PR #5's held-out test), so nothing here is an unbiased estimate. F with Claude Fable, effort medium, one run, "
         "13 options, no palette, no context, no shape filter (the PR #5 configuration as a single run), with one calibration "
         "click per screenshot, against the existing uncalibrated single runs of the same configuration "
         "(`eval/results/results_real.json`, `eval/results/results_heldout.json`, sample 0). One run each; part of any difference is "
         "run-to-run variation (Fable's three uncalibrated runs on the development boxes scored 19, 18 and 17 of 27).", "",
         "Calibration: one labelled box per screenshot, cobblestone, then andesite, then stone_bricks, a cube preferred; left out "
         "of scoring for both columns. Auto-exposure gain then per-channel factors (`app/light.py calibration`).", "",
         "| Screenshot | Set | Calibration box | Gain | Factors R, G, B |", "|---|---|---|---|---|"]
    for f in shots:
        t = next(x for ts in sets.values() for x in ts if x["fixture"] == f and x["id"] == cb[f]["id"])
        c = light.calibration(Image.open(t["screenshot"]).convert("RGB"), t["box"], t["truth"])
        note = {"cobblestone_stairs": " (no cobblestone, andesite or stone_bricks cube; the cobblestone stairs box)",
                "barrel": " (none of the three materials; plainest full-cube texture: barrel, pixel spread 25.7. "
                          "Grindstone's texture is plainer, 21.6, but it is not a full block, so its box includes background)"}.get(t["truth"], "")
        L.append(f"| {sname[f]} | {'development' if sname[f][0] == 'D' else 'held-out'} | #{t['id']} `{t['truth']}`{note} | "
                 f"{c.gain:.2f} | {', '.join(f'{x:.2f}' for x in c.factors)} |")
    L += ["", "| Boxes | Material, no cal → cal | Shape, no cal → cal | Exact, no cal → cal | Fixed | Broken |", "|---|---|---|---|---|---|"]
    rows = []
    for name, ts in list(sets.items()) + [("all", None)]:
        ts = scored(dev_boxes() + heldout_boxes()) if ts is None else scored(ts)
        n = len(ts)
        def cnt(store, what): return sum(m(t, store[rr.key(t)], what) for t in ts)
        fixed = [t for t in ts if not m(t, auto[rr.key(t)], "exact") and m(t, cal[rr.key(t)], "exact")]
        broken = [t for t in ts if m(t, auto[rr.key(t)], "exact") and not m(t, cal[rr.key(t)], "exact")]
        cell = lambda w: f"{cnt(auto, w)} → {cnt(cal, w)} ({pct(cnt(auto, w) / n)} → {pct(cnt(cal, w) / n)})"
        L.append(f"| {name} ({n}) | {cell('material')} | {cell('shape')} | **{cell('exact')}** | {len(fixed)} | {len(broken)} |")
        rows.append((name, n, {w: (cnt(auto, w), cnt(cal, w)) for w in ("material", "shape", "exact")}, len(fixed), len(broken)))
    errs = sum("error" in cal[rr.key(t)] for t in scored(dev_boxes() + heldout_boxes()))
    L += ["", f"Errors: {errs}. Cost: ${sum(cal[rr.key(t)].get('cost_at_call', 0) for t in scored(dev_boxes() + heldout_boxes())) / 51:.4f} per box calibrated.", "",
          "## Per box (exact block changed, or material changed)", "", "| Box | True block | No calibration | Calibration | Exact |", "|---|---|---|---|---|"]
    for t in scored(dev_boxes() + heldout_boxes()):
        a, c = auto[rr.key(t)], cal[rr.key(t)]
        if a.get("block_id") == c.get("block_id"): continue
        ea, ec = m(t, a, "exact"), m(t, c, "exact")
        tag = "fixed" if ec and not ea else "broken" if ea and not ec else "still wrong"
        L.append(f"| {sname[t['fixture']]} #{t['id']} | {t['truth']} | {a.get('block_id', 'error')} | {c.get('block_id', 'error')} | {tag} |")
    L += ["", "Boxes with the same answer either way are not listed. Generated from `eval/results/results_cal_explore.json`.", ""]
    out = rr.REPO_ROOT / "eval" / "out" / "CAL_EXPLORE.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(L))
    for r in rows: print(r)


if __name__ == "__main__":
    main()
