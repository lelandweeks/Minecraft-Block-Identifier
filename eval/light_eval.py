"""Lighting: tune auto-exposure on fixture 01 and the plain wall; set the "too dark" threshold on fixture 01;
show the masked lookup's recall on every set for each correction. No API calls.

    python3.11 -m eval.light_eval      # writes eval/LIGHT.md and eval/light_results.json

Auto-exposure gain for a screenshot = clip(TARGET / (PERCENTILE-th percentile of luminance), 1, GAIN_MAX).
Grid: PERCENTILE in {95, 99} x TARGET in 170..250. Objective on fixture 01 + the plain wall (equal weight):
masked-lookup material recall @1, then @5, then @10. Ties: the target closest to the plain (daylight) wall's own
bright end at that percentile, i.e. the setting that leaves a daylight screenshot as it is.
Too dark: DARK_LUMA = the largest whole number that flags no fixture-01 box (block pixels' mean luminance after
correction), so a daylight box is never flagged; reported on fixture 02 and both walls.
"""
from __future__ import annotations

import itertools
import json
import math

from app import light, mask as fgmask, matlookup
from app.config import REPO_ROOT
from eval.mask_eval import NAMES, tiles_by_set
from eval.run_fg import FIX1, FIX2, image, tkey
from eval.run_v4 import CAL_BLOCK, CAL_CELL, CAL_SET

PERCENTILES = (95.0, 99.0)
TARGETS = tuple(range(170, 251, 10))
KS = (1, 5, 10)
OUT_MD = REPO_ROOT / "eval" / "LIGHT.md"
OUT_JSON = REPO_ROOT / "eval" / "light_results.json"
TUNE = (FIX1, "shape_wall_plain")
SETS = (FIX1, FIX2, "shape_wall_plain", "shape_wall_night")

_cache: dict = {}


def ranked(t: dict, corr: light.Correction) -> list[str]:
    k = (tkey(t), tuple(round(x, 4) for x in corr.per_channel))
    if k not in _cache:
        crop = corr.apply(image(t).crop(tuple(int(round(v)) for v in t["box"])))
        _cache[k] = [x["material"] for x in matlookup.lookup_materials(crop, k=max(KS))["top"]]
    return _cache[k]


def recall(tiles: list[dict], corr_of) -> dict:
    rk = [ranked(t, corr_of(t)) for t in tiles]
    return {f"@{k}": sum(t["material"] in r[:k] for t, r in zip(tiles, rk)) / len(tiles) for k in KS}


def main() -> None:
    sets = tiles_by_set()
    shots = {s: image(sets[s][0]) for s in SETS}
    bright = {s: {p: light.bright_end(shots[s], p) for p in PERCENTILES} for s in SETS}
    grid = []
    for p, tgt in itertools.product(PERCENTILES, TARGETS):
        gains = {s: light.exposure_gain(shots[s], tgt, p) for s in SETS}
        r = {s: recall(sets[s], lambda t, s=s: light.Correction(gains[s])) for s in TUNE}
        mean = {k: sum(r[s][k] for s in TUNE) / len(TUNE) for k in ("@1", "@5", "@10")}
        grid.append({"percentile": p, "target": tgt, "gains": gains, "tune": r, "mean": mean})
        print(f"p{p:g} target {tgt}: gains " + ", ".join(f"{NAMES[s]} {g:.2f}" for s, g in gains.items())
              + f" | mean @1 {100 * mean['@1']:.1f} @5 {100 * mean['@5']:.1f} @10 {100 * mean['@10']:.1f}")
    best_key = max((g["mean"]["@1"], g["mean"]["@5"], g["mean"]["@10"]) for g in grid)
    tied = [g for g in grid if (g["mean"]["@1"], g["mean"]["@5"], g["mean"]["@10"]) == best_key]
    chosen = min(tied, key=lambda g: (abs(g["target"] - bright["shape_wall_plain"][g["percentile"]]), -g["percentile"]))
    P, T = chosen["percentile"], chosen["target"]
    print(f"chosen: percentile {P:g}, target {T} ({len(tied)} settings tied on the objective)")

    def auto(t):
        return light.Correction(light.exposure_gain(image(t), T, P))
    # Too dark: block luminance after auto-exposure.
    lum = {}
    for s in SETS:
        lum[s] = {}
        for t in sets[s]:
            crop = auto(t).apply(image(t).crop(tuple(int(round(v)) for v in t["box"])))
            lum[s][tkey(t)] = light.block_luma(fgmask.foreground(crop))
    dark = math.floor(min(lum[FIX1].values()))
    flags = {s: sum(v < dark for v in lum[s].values()) for s in SETS}
    # Calibration on the night wall (polished_tuff cube cell, left out of scoring).
    cal_cell = next(t for t in sets[CAL_SET] if (t["row"], t["col"]) == CAL_CELL)
    night_shot = image(cal_cell)
    cal = light.Correction(light.exposure_gain(night_shot, T, P))
    cal = light.Correction(cal.gain, light.calibrate(cal.apply(night_shot.crop(tuple(cal_cell["box"]))),
                                                     light.reference_rgb(CAL_BLOCK)), CAL_BLOCK)
    night35 = [t for t in sets[CAL_SET] if t is not cal_cell]
    cal_lum = [light.block_luma(fgmask.foreground(cal.apply(image(t).crop(tuple(t["box"]))))) for t in night35]
    lookup = {}
    for s in SETS:
        ts = night35 if s == CAL_SET else sets[s]
        lookup[s] = {"no correction": recall(ts, lambda t: light.Correction()), "auto-exposure": recall(ts, auto)}
        if s == CAL_SET:
            lookup[s]["auto-exposure + calibration"] = recall(ts, lambda t: cal)
    payload = {"chosen": {"percentile": P, "target": T, "gain_max": light.GAIN_MAX}, "tied": len(tied),
               "bright_end": bright, "gains_at_chosen": {s: light.exposure_gain(shots[s], T, P) for s in SETS},
               "grid": [{k: g[k] for k in ("percentile", "target", "mean")} for g in grid],
               "dark_luma": dark, "dark_flags": flags, "dark_flags_night_after_calibration": sum(v < dark for v in cal_lum),
               "block_luma_range": {s: [round(min(v.values()), 1), round(max(v.values()), 1)] for s, v in lum.items()},
               "calibration": cal.to_json(), "lookup_recall": lookup, "n": {s: len(sets[s]) for s in SETS}}
    OUT_JSON.write_text(json.dumps(payload, indent=1))
    write_md(payload)
    print(json.dumps({k: payload[k] for k in ("chosen", "gains_at_chosen", "dark_luma", "dark_flags",
                                              "dark_flags_night_after_calibration", "calibration")}, indent=1))
    for s, v in lookup.items():
        for name, r in v.items():
            print(f"{NAMES[s]:11s} {name:30s} " + "  ".join(f"{k} {100 * x:5.1f}%" for k, x in r.items()))


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def write_md(p: dict) -> None:
    c = p["chosen"]
    L = ["# Lighting correction", "",
         "Generated by `python -m eval.light_eval` (no API calls).", "",
         "## Auto-exposure", "",
         "One gain for the whole screenshot: gain = clip(target / bright end, 1, "
         f"{c['gain_max']:g}), bright end = a percentile of pixel luminance. Tuned on **fixture 01 and the plain wall "
         "only**, by masked-lookup material recall @1, then @5, then @10 (mean of the two sets); ties go to the "
         "target closest to the plain (daylight) wall's own bright end.", "",
         f"**Chosen: percentile {c['percentile']:g}, target {c['target']}** ({p['tied']} of {len(p['grid'])} settings "
         "tied on the objective).", "",
         "| Screenshot | Bright end p95 | Bright end p99 | Gain at the chosen setting |", "|---|---|---|---|"]
    for s, b in p["bright_end"].items():
        L.append(f"| {NAMES[s]} | {b['95.0']:.1f} | {b['99.0']:.1f} | {p['gains_at_chosen'][s]:.3f} |"
                 if "95.0" in b else f"| {NAMES[s]} | {b[95.0]:.1f} | {b[99.0]:.1f} | {p['gains_at_chosen'][s]:.3f} |")
    L += ["", "The gain only brightens, so a screenshot whose bright end is already above the target is unchanged. "
          "The chosen target lies above the bright end of every test screenshot, so the daylight ones are brightened "
          "a little too (the lookup scored better that way on the tuning sets). Both tuning screenshots are daylight, "
          "so they say little about how far to brighten a night screenshot; the night wall was not used to choose.", "",
          "Objective over the grid (mean of fixture 01 and the plain wall):", "",
          "| Percentile | Target | @1 | @5 | @10 |", "|---|---|---|---|---|"]
    for g in p["grid"]:
        m = g["mean"]
        L.append(f"| {g['percentile']:g} | {g['target']} | {pct(m['@1'])} | {pct(m['@5'])} | {pct(m['@10'])} |")
    cal = p["calibration"]
    L += ["", "## Calibration (night wall)", "",
          f"One click on the polished_tuff cube cell, named `polished_tuff`. Correction for the whole night screenshot: "
          f"gain {cal['gain']:.3f} x per-channel factors R {cal['factors'][0]:.3f}, G {cal['factors'][1]:.3f}, "
          f"B {cal['factors'][2]:.3f} (the moonlight's blue cast is taken out). That cell is left out of every night "
          "score below (35 cells).", "",
          "## Masked-lookup material recall per correction (no model calls)", "",
          "| Set | Correction | @1 | @5 | @10 |", "|---|---|---|---|---|"]
    for s, v in p["lookup_recall"].items():
        n = p["n"][s] - (1 if s == CAL_SET else 0)
        for name, r in v.items():
            L.append(f"| {NAMES[s]} ({n}) | {name} | {pct(r['@1'])} | {pct(r['@5'])} | {pct(r['@10'])} |")
    L += ["", "## Too dark", "",
          f"A box is flagged unsure, reason \"too dark\", when its block pixels (foreground mask) average below "
          f"luminance **{p['dark_luma']}** (0-255) after correction. Set on fixture 01 as the largest whole number that "
          "flags no fixture-01 box.", "", "| Set | Boxes flagged too dark | Block luminance range after auto-exposure |",
          "|---|---|---|"]
    for s, f in p["dark_flags"].items():
        lo, hi = p["block_luma_range"][s]
        L.append(f"| {NAMES[s]} | {f} of {p['n'][s]} | {lo}-{hi} |")
    L.append(f"| night wall, after calibration | {p['dark_flags_night_after_calibration']} of {p['n'][CAL_SET] - 1} | |")
    L += ["", "What the flag catches on the walls: cells whose block pixels stay dark after correction. These are "
          "mostly dark-oak cells and thin posts where the mask could not split the block from the black backdrop, "
          "so the backdrop pulls the average down; after auto-exposure the night wall as a whole is not darker than "
          "the plain wall by this measure. A genuinely dark block (obsidian, blackstone) can also be flagged."]
    OUT_MD.write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
