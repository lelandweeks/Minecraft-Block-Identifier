"""Tune the F/G unsure flag on fixture 01, report on fixture 02. No API calls (reads eval/results_fg.json).

    python -m eval.unsure_fg        # writes eval/UNSURE.md and eval/unsure_fg.json

Flag (app/pipeline.py unsure_reasons):
    unsure = material confidence < T_mat
          or shape confidence    < T_shape
          or the lookup's top material differs from the model's material   (optional)
          or material + shape is not a real block                           (always)
          [or the lookup's best distance > T_dist: tested, kept only if it lowers the flag count]

Goal on fixture 01: catch at least 80% of wrong answers (exact block, strict) with the fewest flags;
ties go to more wrong answers caught. The trade-off curve (fewest flags for each share of wrong answers
caught) is written for both fixtures.
"""
from __future__ import annotations

import itertools
import json
import math

from app.config import REPO_ROOT
from eval.run_fg import FIX1, FIX2, OUT_JSON, gt_tiles, tkey

TARGET = 0.80
CONF = [round(0.05 * i, 2) for i in range(21)]   # 0.0 = signal off
OUT_MD = REPO_ROOT / "eval" / "UNSURE.md"
OUT_JSON2 = REPO_ROOT / "eval" / "unsure_fg.json"


def rows(cond: str, store: dict, fixture: str) -> list[dict]:
    out = []
    for t in gt_tiles():
        if t["fixture"] != fixture:
            continue
        r = store.get(tkey(t))
        if r is None:
            continue
        if "error" in r:
            out.append({"wrong": True, "error": True})
            continue
        out.append({"wrong": r["block_id"] != t["truth"], "error": False,
                    "mat_conf": r["materials_top3"][0]["confidence"] if r["materials_top3"] else 0.0,
                    "shape_conf": r["shape_confidence"],
                    "disagree": bool(r["lookup_top10"]) and r["lookup_top10"][0][0] != r["material"],
                    "not_exact": not r["exact"],
                    "dist": r["lookup_top10"][0][1] if r["lookup_top10"] else math.inf})
    return out


def flag(x: dict, tm: float, ts: float, dis: bool, td: float, compose: bool = True) -> bool:
    if x["error"]:
        return True
    return ((compose and x["not_exact"]) or x["mat_conf"] < tm or x["shape_conf"] < ts or (dis and x["disagree"])
            or x["dist"] > td)


def metrics(xs: list[dict], p: tuple) -> dict:
    f = [flag(x, *p) for x in xs]   # p = (T_mat, T_shape, disagree, T_dist[, compose])
    w = [x["wrong"] for x in xs]
    nw = sum(w)
    caught = sum(a and b for a, b in zip(f, w))
    return {"n": len(xs), "n_wrong": nw, "n_flagged": sum(f), "caught": caught,
            "wrong_caught": caught / nw if nw else None, "flag_rate": sum(f) / len(xs),
            "flags_on_right": (sum(f) - caught) / sum(f) if sum(f) else None}


def tune(cond: str, store: dict) -> dict:
    f1, f2 = rows(cond, store, FIX1), rows(cond, store, FIX2)
    dists = sorted({x["dist"] for x in f1 if not x["error"]})
    dgrid = [math.inf] + [round((a + b) / 2, 5) for a, b in zip(dists, dists[1:])][::3]
    results = []
    for tm, ts, dis, td in itertools.product(CONF, CONF, (False, True), dgrid):
        p = (tm, ts, dis, td)
        results.append((p, metrics(f1, p)))
    ok = [(p, m) for p, m in results if m["wrong_caught"] is not None and m["wrong_caught"] >= TARGET]
    best_p, best_m = min(ok, key=lambda pm: (pm[1]["n_flagged"], -pm[1]["caught"], pm[0][3] != math.inf))
    no_dist = [(p, m) for p, m in ok if p[3] == math.inf]
    nd_p, nd_m = min(no_dist, key=lambda pm: (pm[1]["n_flagged"], -pm[1]["caught"]))
    dist_earns = best_m["n_flagged"] < nd_m["n_flagged"]
    chosen = best_p if dist_earns else nd_p
    # Trade-off curve on fixture 01: fewest flags for each number of wrong answers caught (every signal allowed).
    curve = {}
    for p, m in results:
        c = m["caught"]
        if c not in curve or m["n_flagged"] < curve[c][1]["n_flagged"]:
            curve[c] = (p, m)
    front = []
    for c in sorted(curve):
        p, m = curve[c]
        if front and m["n_flagged"] <= front[-1][1]["n_flagged"]:
            front[-1] = (p, m)  # dominated point: same or fewer flags catch more
            continue
        front.append((p, m))
    return {"chosen": {"t_material": chosen[0], "t_shape": chosen[1], "disagree": chosen[2],
                       "t_dist": None if chosen[3] == math.inf else chosen[3]},
            "distance_signal_earns_its_place": dist_earns,
            "best_with_distance": {"params": list(best_p), "fixture_01": best_m},
            "best_without_distance": {"params": list(nd_p), "fixture_01": nd_m},
            "fixture_01": metrics(f1, chosen), "fixture_02": metrics(f2, chosen),
            "signals_alone_fixture_02": {
                f"material confidence < {chosen[0]}" + (" (off in the chosen rule)" if chosen[0] == 0 else ""):
                    metrics(f2, (chosen[0], 0.0, False, math.inf, False)),
                f"shape confidence < {chosen[1]}" + (" (off in the chosen rule)" if chosen[1] == 0 else ""):
                    metrics(f2, (0.0, chosen[1], False, math.inf, False)),
                "lookup/model disagreement" + ("" if chosen[2] else " (off in the chosen rule)"):
                    metrics(f2, (0.0, 0.0, True, math.inf, False)),
                ("lookup distance > %.3f" % chosen[3] if chosen[3] != math.inf else "lookup distance (off in the chosen rule)"):
                    metrics(f2, (0.0, 0.0, False, chosen[3], False)),
                "material + shape is not a real block": metrics(f2, (0.0, 0.0, False, math.inf, True))},
            "curve": [{"t_material": p[0], "t_shape": p[1], "disagree": p[2],
                       "t_dist": None if p[3] == math.inf else round(p[3], 4), "fixture_01": m,
                       "fixture_02": metrics(f2, p)} for p, m in front]}


def _p(x) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def main() -> None:
    store = json.loads(OUT_JSON.read_text())["by_condition"]
    out = {c: tune(c, store[c]) for c in ("F", "G") if c in store and store[c]}
    OUT_JSON2.write_text(json.dumps(out, indent=1, default=str))
    L = ["# Unsure flag for F and G", "",
         "Generated by `python -m eval.unsure_fg` from `eval/results_fg.json` (no API calls). A tile is "
         "\"wrong\" when the final block is not the labelled block (strict). Thresholds are chosen on "
         f"**fixture 01 only**: catch at least {int(TARGET * 100)}% of wrong answers with the fewest flags. "
         "Fixture 02 is held out. Errors (no answer) always count as flagged and wrong.", ""]
    for c, u in out.items():
        ch = u["chosen"]
        L += [f"## {c}", "",
              f"Chosen rule: material confidence < **{ch['t_material']}**, or shape confidence < **{ch['t_shape']}** (0 = off)"
              + (", or the lookup's top material differs from the model's" if ch["disagree"] else "")
              + ", or material + shape is not a real block"
              + (f", or lookup distance > {ch['t_dist']:.3f}" if ch["t_dist"] is not None else "") + ".",
              "The raw lookup-distance threshold " + ("**earns its place** (fewer flags on fixture 01 at the same target)."
                                                       if u["distance_signal_earns_its_place"] else
                                                       "**was dropped**: adding it never lowered the flag count on fixture 01 at the target."), "",
              "| Set | Wrong answers | Wrong caught | Tiles flagged | Flags on right answers |", "|---|---|---|---|---|"]
        for fx in ("fixture_01", "fixture_02"):
            m = u[fx]
            L.append(f"| {fx.replace('_', ' ')} | {m['n_wrong']}/{m['n']} | {_p(m['wrong_caught'])} ({m['caught']}) "
                     f"| {_p(m['flag_rate'])} ({m['n_flagged']}) | {_p(m['flags_on_right'])} |")
        L += ["", "Each signal alone on fixture 02 (chosen thresholds):", "",
              "| Signal | Wrong caught | Tiles flagged |", "|---|---|---|"]
        L += [f"| {k} | {_p(m['wrong_caught'])} | {_p(m['flag_rate'])} |" for k, m in u["signals_alone_fixture_02"].items()]
        L += ["", f"Trade-off curve ({c}): for each share of wrong answers caught on fixture 01, the rule with the fewest "
              "flags there, and what the same rule does on fixture 02.", "",
              "| T_material | T_shape | Disagreement | T_dist | 01 wrong caught | 01 tiles flagged | 02 wrong caught | 02 tiles flagged |",
              "|---|---|---|---|---|---|---|---|"]
        L += [f"| {r['t_material']} | {r['t_shape']} | {'on' if r['disagree'] else 'off'} | {r['t_dist'] if r['t_dist'] is not None else 'off'} | {_p(r['fixture_01']['wrong_caught'])} "
              f"| {_p(r['fixture_01']['flag_rate'])} | {_p(r['fixture_02']['wrong_caught'])} | {_p(r['fixture_02']['flag_rate'])} |"
              for r in u["curve"]]
        L.append("")
    OUT_MD.write_text("\n".join(L))
    for c, u in out.items():
        print(c, u["chosen"], "01:", u["fixture_01"], "02:", u["fixture_02"])


if __name__ == "__main__":
    main()
