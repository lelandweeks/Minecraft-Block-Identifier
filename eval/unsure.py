"""Tune the unsure flag on fixture 01, report it on fixture 02. No API calls.

E's flag (the app's rule, app/verify.py is_unsure_lookup):
    unsure = top confidence < T_conf
          or best lookup distance > T_dist
          or the lookup's top match and the model's top match have different flat textures
D's flag (lookup only): unsure = best lookup distance > T_dist_D

Objective on fixture 01: balanced accuracy at catching wrong answers (strict), i.e. the mean of
"share of wrong answers flagged" and "share of right answers not flagged". Ties go to fewer flags.
Called by eval/run_de.py, which writes the section into eval/RESULTS.md.
"""
from __future__ import annotations

import math

from app import lookup
from app.verify import is_unsure_lookup

FIX1, FIX2 = "fixture_a3_groundtruth_01", "fixture_a3_groundtruth_02"
CONF_GRID = [round(0.05 * i, 2) for i in range(21)]  # 0.0 means the confidence signal is off


def flag_e(t: dict, t_conf: float, t_dist: float, use_conf=True, use_dist=True, use_disagree=True) -> bool:
    top3 = t["conds"]["E"]["top3"]
    if use_conf and use_dist and use_disagree:
        return is_unsure_lookup(top3, tuple(t["lookup"][0]), t_conf, t_dist)   # the app's rule
    if not top3:
        return True
    lk_id, lk_d = t["lookup"][0]
    return ((use_conf and top3[0]["confidence"] < t_conf) or (use_dist and lk_d > t_dist)
            or (use_disagree and not lookup.same_texture(lk_id, top3[0]["block_id"])))


def flag_d(t: dict, t_dist: float) -> bool:
    return t["lookup"][0][1] > t_dist


def right(t: dict, cond: str) -> bool:
    top3 = t["conds"][cond]["top3"]
    return bool(top3) and top3[0]["block_id"] == t["truth"]


def metrics(tiles: list[dict], cond: str, flags: list[bool]) -> dict:
    ok = [right(t, cond) for t in tiles]
    n_wrong, n_right, n_flag = ok.count(False), ok.count(True), sum(flags)
    caught = sum(f and not o for f, o in zip(flags, ok))
    false_flags = sum(f and o for f, o in zip(flags, ok))
    tpr = caught / n_wrong if n_wrong else 0.0
    tnr = (n_right - false_flags) / n_right if n_right else 0.0
    return {"n": len(tiles), "n_wrong": n_wrong, "n_flagged": n_flag,
            "wrong_flagged_unsure": tpr,
            "flags_on_right_answers": false_flags / n_flag if n_flag else None,
            "right_answers_flagged": false_flags / n_right if n_right else None,
            "flag_rate": n_flag / len(tiles), "balanced_accuracy": (tpr + tnr) / 2}


def dist_grid(tiles: list[dict]) -> list[float]:
    ds = sorted({t["lookup"][0][1] for t in tiles})
    return [(a + b) / 2 for a, b in zip(ds, ds[1:])] + [math.inf]


def tune(tiles: list[dict]) -> dict:
    f1 = [t for t in tiles if t["fixture"] == FIX1]
    f2 = [t for t in tiles if t["fixture"] == FIX2]
    best_e = None
    for tc in CONF_GRID:
        for td in dist_grid(f1):
            m = metrics(f1, "E", [flag_e(t, tc, td) for t in f1])
            k = (m["balanced_accuracy"], -m["n_flagged"])
            if best_e is None or k > best_e[0]:
                best_e = (k, tc, td, m)
    _, tc, td, m1 = best_e
    best_d = None
    for tdd in dist_grid(f1):
        m = metrics(f1, "D", [flag_d(t, tdd) for t in f1])
        k = (m["balanced_accuracy"], -m["n_flagged"])
        if best_d is None or k > best_d[0]:
            best_d = (k, tdd, m)
    _, tdd, md1 = best_d

    def on02(fn):
        return metrics(f2, "E", [fn(t) for t in f2])

    return {
        "objective": "balanced accuracy at flagging wrong answers (strict), fixture 01; ties -> fewer flags",
        "E": {"conf_threshold": tc, "dist_threshold": td, "fixture_01": m1,
              "fixture_02": on02(lambda t: flag_e(t, tc, td)),
              "fixture_02_v1_rule": on02(lambda t: t["conds"]["E"]["unsure"]),
              "fixture_02_confidence_only": on02(lambda t: flag_e(t, tc, td, use_dist=False, use_disagree=False)),
              "fixture_02_distance_only": on02(lambda t: flag_e(t, tc, td, use_conf=False, use_disagree=False)),
              "fixture_02_disagreement_only": on02(lambda t: flag_e(t, tc, td, use_conf=False, use_dist=False))},
        "D": {"dist_threshold": tdd, "fixture_01": md1,
              "fixture_02": metrics(f2, "D", [flag_d(t, tdd) for t in f2])},
    }


def _p(x) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def section(u: dict) -> list[str]:
    e, d = u["E"], u["D"]
    rows = [("E, tuned rule (all three signals)", e["fixture_02"]),
            ("E, v1 rule (confidence < 0.6 or step-1 top differs)", e["fixture_02_v1_rule"]),
            (f"E, confidence < {e['conf_threshold']} only", e["fixture_02_confidence_only"]),
            (f"E, lookup distance > {e['dist_threshold']:.2f} only", e["fixture_02_distance_only"]),
            ("E, lookup top and model top have different textures only", e["fixture_02_disagreement_only"]),
            (f"D, lookup distance > {d['dist_threshold']:.2f}", d["fixture_02"])]
    L = ["## Unsure flag (tuned on fixture 01, reported on fixture 02)", "",
         "E's flag: unsure when the top confidence is below **T_conf = "
         f"{e['conf_threshold']}**, or the best texture-lookup distance is above **T_dist = {e['dist_threshold']:.2f}**, "
         "or the lookup's top match and the model's top match have different flat textures. "
         f"D's flag: unsure when the best lookup distance is above **{d['dist_threshold']:.2f}**. "
         "Distances are in the units of the chosen lookup function (`hist`, see `eval/LOOKUP.md`).",
         f"Thresholds chosen on fixture 01 by {u['objective']}. Fixture 01 values for the tuned E rule: "
         f"{_p(e['fixture_01']['wrong_flagged_unsure'])} of wrong answers flagged, "
         f"{_p(e['fixture_01']['flags_on_right_answers'])} of flags on right answers.", "",
         "Fixture 02 only (96 tiles, strict):", "",
         "| Flag rule | Wrong answers flagged unsure | Flags on right answers | Right answers flagged | Tiles flagged | Balanced accuracy |",
         "|---|---|---|---|---|---|"]
    for name, m in rows:
        L.append(f"| {name} | {_p(m['wrong_flagged_unsure'])} ({m['n_wrong']} wrong) | {_p(m['flags_on_right_answers'])} "
                 f"| {_p(m['right_answers_flagged'])} | {m['n_flagged']}/{m['n']} | {_p(m['balanced_accuracy'])} |")
    L.append("")
    return L
