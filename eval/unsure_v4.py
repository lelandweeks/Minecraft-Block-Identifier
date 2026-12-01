"""Retune the unsure flag for the app's default method on fixture 01; report on fixture 02 and both walls.
No API calls (reads eval/results_v4.json at the final settings).

    python -m eval.unsure_v4 H         # adds H to eval/unsure_v4.json and rewrites eval/UNSURE_V4.md
    python -m eval.unsure_v4 H3

Signals (always on: material + shape is not a real block; "too dark" after correction, app/light.py):
    F:  material confidence < T_mat, shape confidence < T_shape, lookup and model disagree (on/off),
        lookup distance > T_dist
    H:  shape confidence < T_shape, lookup's top two materials closer than T_gap
    H3: shape confidence < T_shape; when the lookup decided: top two closer than T_gap; when call 2 decided:
        it disagrees with the lookup (on/off), or its confidence < T_mat
Goal on fixture 01 (as in PR #3): catch at least 80% of wrong answers (exact block, strict) with the fewest flags;
ties go to more wrong answers caught.
"""
from __future__ import annotations

import itertools
import json
import math
import sys

from app import light
from app.config import REPO_ROOT
from eval.report_v4 import FINAL, night35
from eval.run_fg import FIX1, FIX2, tkey
from eval.run_v4 import CAL_SET, OUT_JSON, cond_key, tiles_for

TARGET = 0.80
CONF = [round(0.05 * i, 2) for i in range(21)]
OUT_MD = REPO_ROOT / "eval" / "UNSURE_V4.md"
OUT_J = REPO_ROOT / "eval" / "unsure_v4.json"
NAMES = {FIX1: "fixture 01", FIX2: "fixture 02", "shape_wall_plain": "plain wall", CAL_SET: "night wall (35)"}


def rows(store: dict, tiles: list[dict]) -> list[dict]:
    out = []
    for t in tiles:
        r = store.get(tkey(t))
        if r is None:
            continue
        if "error" in r:
            out.append({"wrong": True, "error": True})
            continue
        lk = r["lookup_top10"]
        top = r["materials_top3"][0] if r["materials_top3"] else [None, None, None]
        out.append({"wrong": r["block_id"] != t["truth"], "error": False, "not_exact": not r["exact"],
                    "dark": r["block_luma"] < light.DARK_LUMA,
                    "shape_conf": r["shape_confidence"], "mat_conf": top[1] if top[1] is not None else 1.0,
                    "lookup_decided": not r["material_call"],
                    "gap": lk[1][1] - lk[0][1] if len(lk) > 1 else math.inf,
                    "disagree": bool(lk) and lk[0][0] != r["material"], "dist": lk[0][1] if lk else math.inf})
    return out


def flag(method: str, x: dict, p: tuple) -> bool:
    if x["error"] or x["not_exact"] or x["dark"]:
        return True
    if method == "F":
        tm, ts, dis, td = p
        return x["mat_conf"] < tm or x["shape_conf"] < ts or (dis and x["disagree"]) or x["dist"] > td
    if method == "H":
        ts, tg = p
        return x["shape_conf"] < ts or x["gap"] < tg
    ts, tg, dis, tm = p
    if x["shape_conf"] < ts:
        return True
    if x["lookup_decided"]:
        return x["gap"] < tg
    return (dis and x["disagree"]) or x["mat_conf"] < tm


def metrics(method: str, xs: list[dict], p: tuple) -> dict:
    f = [flag(method, x, p) for x in xs]
    w = [x["wrong"] for x in xs]
    nw, caught = sum(w), sum(a and b for a, b in zip(f, w))
    return {"n": len(xs), "n_wrong": nw, "n_flagged": sum(f), "caught": caught,
            "wrong_caught": caught / nw if nw else None, "flag_rate": sum(f) / len(xs) if xs else None}


def grid(method: str, f1: list[dict]):
    gaps = sorted({x["gap"] for x in f1 if not x["error"] and x["gap"] != math.inf})
    ggrid = [0.0] + [round((a + b) / 2, 5) for a, b in zip(gaps, gaps[1:])][::2]
    if method == "F":
        ds = sorted({x["dist"] for x in f1 if not x["error"]})
        dgrid = [math.inf] + [round((a + b) / 2, 5) for a, b in zip(ds, ds[1:])][::3]
        return itertools.product(CONF, CONF, (False, True), dgrid)
    if method == "H":
        return itertools.product(CONF, ggrid)
    return itertools.product(CONF, ggrid, (False, True), CONF)


def names(method: str, p: tuple) -> dict:
    keys = {"F": ("t_material", "t_shape", "disagree", "t_dist"), "H": ("t_shape", "t_gap"),
            "H3": ("t_shape", "t_gap", "disagree", "t_material")}[method]
    return {k: (None if v == math.inf else v) for k, v in zip(keys, p)}


def main(method: str) -> None:
    payload = json.loads(OUT_JSON.read_text())
    store = payload["by_condition"][cond_key(method, FINAL["light"], FINAL["examples"], FINAL["rot"], FINAL["mask"])]
    tiles = tiles_for(["fixture01", "fixture02", "plain", "night"])
    tiles[CAL_SET] = night35(tiles)
    data = {s: rows(store, ts) for s, ts in tiles.items()}
    f1 = data[FIX1]
    results = [(p, metrics(method, f1, p)) for p in grid(method, f1)]
    ok = [(p, m) for p, m in results if m["wrong_caught"] is not None and m["wrong_caught"] >= TARGET]
    best_p, best_m = min(ok, key=lambda pm: (pm[1]["n_flagged"], -pm[1]["caught"]))
    rule = names(method, best_p)
    report = {s: metrics(method, xs, best_p) for s, xs in data.items()}
    before = {s: {"n_flagged": sum(x.get("dark", False) and not x["error"] for x in xs)} for s, xs in data.items()}
    out = {"method": method, "settings": dict(FINAL), "rule": rule, "fixture_01": best_m,
           "report": {s: m for s, m in report.items()}, "dark_luma": light.DARK_LUMA, "too_dark_flags": before}
    allj = json.loads(OUT_J.read_text()) if OUT_J.is_file() else {}
    allj = {k: v for k, v in allj.items() if isinstance(v, dict) and "rule" in v}   # one entry per method
    allj[method] = out
    OUT_J.write_text(json.dumps(allj, indent=1))
    from app.config import settings
    L = ["# Unsure flags (PR #4)", "",
         "Generated by `python -m eval.unsure_v4 <method>` (no API calls) from the runs at the final settings (mask, "
         "auto-exposure, shape examples, no rotations). Tuned on **fixture 01 only**: catch at least 80% of wrong "
         "answers (exact block, strict) with the fewest flags. Always flagged as well: a material + shape that is not "
         f"a real block, and \"too dark\" (block pixels below luminance {light.DARK_LUMA:g} after correction).", "",
         f"The app default is **{settings.app_method}** with `{settings.app_model or 'the method' + chr(39) + 's own model'}` "
         "(set by the real-build test, eval/REAL.md); its unsure rule is in `app/config.py`.", ""]
    for meth, o in allj.items():
        L += [f"## {meth}", "", "Chosen rule: " + ", ".join(f"{k} = {v}" for k, v in o["rule"].items()) + ".", "",
              "| Set | Boxes | Wrong | Wrong answers flagged | Boxes flagged | Flagged too dark |", "|---|---|---|---|---|---|"]
        for s, m in o["report"].items():
            wc = "n/a" if m["wrong_caught"] is None else f"{100 * m['wrong_caught']:.1f}% ({m['caught']} of {m['n_wrong']})"
            L.append(f"| {NAMES[s]} | {m['n']} | {m['n_wrong']} | {wc} | {100 * m['flag_rate']:.1f}% ({m['n_flagged']}) | "
                     f"{o['too_dark_flags'][s]['n_flagged']} |")
        L.append("")
    OUT_MD.write_text("\n".join(L))
    print(json.dumps({"rule": rule, "report": {NAMES[s]: m for s, m in report.items()}}, indent=1))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "H3")
