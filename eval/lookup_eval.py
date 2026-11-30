"""Measure texture-lookup candidate recall. No API calls.

    python -m eval.lookup_eval

Each distance function is tuned on fixture 01 only (small grid). The best function on fixture 01
is picked by strict recall@12, then recall@5, then recall@1, and only that one is scored on fixture 02.
Writes eval/LOOKUP.md and eval/lookup_results.json (block IDs and numbers only, no images).
"""
from __future__ import annotations

import itertools
import json
import time

from app import lookup
from eval.equivalences import same_look
from eval.run import OUT_DIR, load_tiles, tile_image

KS = (1, 5, 12)
FIX1, FIX2 = "fixture_a3_groundtruth_01", "fixture_a3_groundtruth_02"

GRID = {
    "pixel": [{"brightness": "lshift", "shift": s} for s in (0, 1)]
    + [{"brightness": "gain", "gain_max": g, "shift": s} for g, s in itertools.product((1.25, 1.5, 2.0, 3.0), (0, 1))],
    # (match_brightness, gain_max) pairs; l_weight x hist_weight is swept inside each pair.
    "hist_brightness": [(False, 2.0)] + [(True, g) for g in (1.25, 1.5, 2.0, 3.0)],
    "hist_l_weight": (0.0, 0.25, 0.5, 1.0, 2.0),
    "hist_weight": (0.0, 10.0, 20.0, 40.0, 80.0, 160.0, 320.0, 640.0, 1280.0),
    "blend_pixel_share": (0.1, 0.25, 0.5, 0.75),
}
LABELS = {
    "pixel": "(a) per-pixel Lab distance after matching mean brightness",
    "hist": "(b) mean Lab colour + Lab colour histogram",
    "blend": "(c) blend of (a) and (b)",
}


def recall(tiles: list[dict], ranked: list[list[str]]) -> dict:
    out = {}
    for kind, match in (("strict", lambda a, b: a == b), ("look_identical", same_look)):
        out[kind] = {f"@{k}": sum(any(match(b, t["truth"]) for b in r[:k]) for t, r in zip(tiles, ranked)) / len(tiles)
                     for k in KS}
    return out


def top_ids(d, dedupe=True) -> list[str]:
    return [b for b, _ in lookup.rank(d, dedupe, max(KS))]


def ranked_ids(qs, method, params, dedupe=True) -> list[list[str]]:
    return [top_ids(lookup.distances(q, method, params), dedupe) for q in qs]


def key(r: dict) -> tuple:
    s = r["strict"]
    return (s["@12"], s["@5"], s["@1"])


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def main() -> None:
    t0 = time.time()
    tiles = load_tiles()
    for t in tiles:
        t["q"] = lookup.query_rgb(tile_image(t))
    f1 = [t for t in tiles if t["fixture"] == FIX1]
    f2 = [t for t in tiles if t["fixture"] == FIX2]
    q1 = [t["q"] for t in f1]

    grid_results, best = [], {}

    def consider(method, p, r):
        grid_results.append({"method": method, "params": p, "fixture_01": r})
        if method not in best or key(r) > key(best[method]["fixture_01"]):
            best[method] = {"params": p, "fixture_01": r}

    for p in GRID["pixel"]:
        consider("pixel", p, recall(f1, ranked_ids(q1, "pixel", p)))
    idx = lookup.index()
    for mb, g in GRID["hist_brightness"]:
        parts = [lookup.hist_parts(q, idx, mb, g) for q in q1]   # computed once, reweighted below
        for lw, hw in itertools.product(GRID["hist_l_weight"], GRID["hist_weight"]):
            p = {"l_weight": lw, "hist_weight": hw, "match_brightness": mb, "gain_max": g}
            consider("hist", p, recall(f1, [top_ids(lookup.combine_hist(pt, lw, hw)) for pt in parts]))
    for share in GRID["blend_pixel_share"]:
        p = {"pixel_share": share, "pixel_params": best["pixel"]["params"], "hist_params": best["hist"]["params"]}
        consider("blend", p, recall(f1, ranked_ids(q1, "blend", p)))

    for m in best:
        best[m]["fixture_01_no_dedupe"] = recall(f1, ranked_ids(q1, m, best[m]["params"], dedupe=False))
    chosen = max(best, key=lambda m: key(best[m]["fixture_01"]))
    cp = best[chosen]["params"]
    q2 = [t["q"] for t in f2]
    chosen_02 = recall(f2, ranked_ids(q2, chosen, cp))
    chosen_02_raw = recall(f2, ranked_ids(q2, chosen, cp, dedupe=False))

    in_code = {"method": lookup.DEFAULT_METHOD, "params": lookup.PARAMS[lookup.DEFAULT_METHOD]}
    if in_code != {"method": chosen, "params": cp}:
        print(f"WARNING: app/lookup.py uses {in_code}, but this run chose {chosen} {cp}. Update PARAMS.")
    report = lookup.texture_report()
    payload = {"run_finished": time.strftime("%Y-%m-%d %H:%M:%S"), "wall_seconds": round(time.time() - t0, 1),
               "selection": "best strict recall@12 on fixture 01, then @5, then @1",
               "best_per_function": best, "chosen": chosen, "chosen_params": cp,
               "chosen_fixture_02": chosen_02, "chosen_fixture_02_no_dedupe": chosen_02_raw,
               "params_in_app_lookup_py": in_code, "grid": grid_results, "texture_report": report}

    L = ["# Texture lookup: candidate recall", "",
         f"No API calls. {len(f1)} tiles in fixture 01, {len(f2)} in fixture 02. Run finished {payload['run_finished']}.",
         "Query = tile resized to 16x16 with area averaging. Ranking over all "
         f"{report['indexed']} valid block textures, with identical textures collapsed to one entry "
         f"({report['distinct_textures']} distinct textures; full blocks win ties, e.g. `oak_planks` over `oak_stairs`).",
         "Recall@k = share of tiles whose true block is in the top k. Look-identical (LI) also counts "
         "`infested_X`=`X`, `waxed_X`=`X`, `petrified_oak_slab`=`oak_slab`.", "",
         "## Fixture 01 (tuning set), best settings per distance function", "",
         "| Distance function | Settings (tuned on 01) | @1 strict | @5 strict | @12 strict | @1 LI | @5 LI | @12 LI |",
         "|---|---|---|---|---|---|---|---|"]
    for m in ("pixel", "hist", "blend"):
        b = best[m]; s = b["fixture_01"]["strict"]; li = b["fixture_01"]["look_identical"]
        L.append(f"| {LABELS[m]} | `{json.dumps(b['params'])}` | {pct(s['@1'])} | {pct(s['@5'])} | {pct(s['@12'])} "
                 f"| {pct(li['@1'])} | {pct(li['@5'])} | {pct(li['@12'])} |")
    L += ["", "Same settings without collapsing identical textures (shape variants such as `stone_slab` "
          "take their own slots):", "",
          "| Distance function | @1 strict | @5 strict | @12 strict | @1 LI | @5 LI | @12 LI |", "|---|---|---|---|---|---|---|"]
    for m in ("pixel", "hist", "blend"):
        s = best[m]["fixture_01_no_dedupe"]["strict"]; li = best[m]["fixture_01_no_dedupe"]["look_identical"]
        L.append(f"| {LABELS[m]} | {pct(s['@1'])} | {pct(s['@5'])} | {pct(s['@12'])} "
                 f"| {pct(li['@1'])} | {pct(li['@5'])} | {pct(li['@12'])} |")
    s2, li2 = chosen_02["strict"], chosen_02["look_identical"]
    r2s, r2l = chosen_02_raw["strict"], chosen_02_raw["look_identical"]
    def best_where(method, pred):
        rows = [g for g in grid_results if g["method"] == method and pred(g["params"])]
        return max(rows, key=lambda g: key(g["fixture_01"]))
    variants = [
        ("(a) brightness matched by L* shift (literal), no shift search",
         best_where("pixel", lambda p: p["brightness"] == "lshift" and p["shift"] == 0)),
        ("(a) L* shift + one-texel shift search", best_where("pixel", lambda p: p["brightness"] == "lshift" and p["shift"] == 1)),
        ("(a) sRGB gain (crop only brightened), no shift search",
         best_where("pixel", lambda p: p["brightness"] == "gain" and p["shift"] == 0)),
        ("(a) sRGB gain + one-texel shift search", best_where("pixel", lambda p: p["brightness"] == "gain" and p["shift"] == 1)),
        ("(b) no brightness matching (literal)", best_where("hist", lambda p: not p["match_brightness"])),
        ("(b) with the sRGB brightness gain", best_where("hist", lambda p: p["match_brightness"])),
    ]
    idx = lookup.index()
    ratios = sorted(float((t["q"] @ lookup.LUMA).mean() / idx.mean_luma[idx.ids.index(t["truth"])]) for t in f1)
    med_ratio = ratios[len(ratios) // 2]
    payload["fixture_01_median_tile_to_texture_brightness"] = med_ratio
    L += ["", "Variants inside (a) and (b), best setting of each on fixture 01 (strict). The literal versions "
          f"lose badly: in-game faces are darker than the flat texture (median tile/texture brightness ratio "
          f"{med_ratio:.2f} on fixture 01) and tiles sit up to about one texel off the texture grid.", "",
          "| Variant | Settings | @1 | @5 | @12 |", "|---|---|---|---|---|"]
    for name, g in variants:
        s_ = g["fixture_01"]["strict"]
        L.append(f"| {name} | `{json.dumps(g['params'])}` | {pct(s_['@1'])} | {pct(s_['@5'])} | {pct(s_['@12'])} |")
    L += ["", f"**Chosen on fixture 01: {LABELS[chosen]}** ({payload['selection']}).", "",
          "Tuning used fixture 01 only. Disclosure: while building this, the grid was widened three times "
          "(adding the brightness gain, the one-texel shift search, larger histogram weights and lower gain caps), "
          "and each development run printed the chosen function's fixture 02 recall. "
          "No setting was picked by looking at fixture 02.", "",
          f"`app/lookup.py` uses method `{in_code['method']}` with `{json.dumps(in_code['params'])}`"
          + (" (matches this run)." if in_code == {"method": chosen, "params": cp} else " (DOES NOT match this run)."), "",
          "## Fixture 02 (held out), chosen function only", "",
          "| | @1 strict | @5 strict | @12 strict | @1 LI | @5 LI | @12 LI |", "|---|---|---|---|---|---|---|",
          f"| identical textures collapsed | {pct(s2['@1'])} | {pct(s2['@5'])} | {pct(s2['@12'])} | {pct(li2['@1'])} | {pct(li2['@5'])} | {pct(li2['@12'])} |",
          f"| not collapsed | {pct(r2s['@1'])} | {pct(r2s['@5'])} | {pct(r2s['@12'])} | {pct(r2l['@1'])} | {pct(r2l['@5'])} | {pct(r2l['@12'])} |",
          "", "## Texture handling", "",
          f"- {report['texture_files']} texture files; {report['indexed']} indexed (one per valid block ID).",
          f"- Not indexed, not a valid block ID ({len(report['excluded_not_a_valid_block_id'])}): "
          + ", ".join(f"`{b}`" for b in report["excluded_not_a_valid_block_id"]) + ".",
          f"- Valid IDs with no texture file: {len(report['excluded_missing_texture'])}. "
          f"Fully transparent textures: {len(report['excluded_fully_transparent'])}.",
          f"- Animation strips, first 16x16 frame used ({len(report['animation_strips_first_frame_used'])}): "
          + ", ".join(f"`{b}`" for b in report["animation_strips_first_frame_used"]) + ".",
          f"- Taller-than-wide but not animation strips, whole image area-averaged to 16x16 "
          f"({len(report['non_square_resized_whole'])}): " + ", ".join(f"`{b}`" for b in report["non_square_resized_whole"]) + ".",
          f"- Textures with transparent pixels ({len(report['with_transparent_pixels'])}): pixels weighted by alpha; "
          "fully transparent pixels ignored.",
          f"- Grayscale textures ({len(report['grayscale_textures'])}): " + ", ".join(f"`{b}`" for b in report["grayscale_textures"]) + ".",
          "- Of the blocks the game tints at render time:",
          "  - grayscale here, so the game's tint was applied: " + ", ".join(f"`{b}`" for b in report["tinted_in_game_grayscale_here_tint_applied"]) + ";",
          "  - grayscale here, left untinted: " + (", ".join(f"`{b}`" for b in report["tinted_in_game_grayscale_here_untinted"]) or "none") + ";",
          "  - already coloured in this folder, used as is: " + ", ".join(f"`{b}`" for b in report["tinted_in_game_already_coloured_here"]) + ";",
          "  - no texture file: " + (", ".join(f"`{b}`" for b in report["tinted_in_game_no_texture_file"]) or "none") + ".",
          "  The other grayscale textures (stone, cobblestone, iron, glass and so on) are grey in game too.",
          f"- Identical-texture groups: {len(report['identical_texture_groups'])} (full list in `eval/lookup_results.json`).", ""]
    (OUT_DIR / "LOOKUP.md").write_text("\n".join(L))
    (OUT_DIR / "lookup_results.json").write_text(json.dumps(payload, indent=1))

    for m in ("pixel", "hist", "blend"):
        print(m, best[m]["params"], "01:", best[m]["fixture_01"], "| no dedupe:", best[m]["fixture_01_no_dedupe"])
    print("chosen", chosen, cp, "02:", chosen_02, "| no dedupe:", chosen_02_raw)
    print("in app/lookup.py:", in_code)
    print(f"{time.time() - t0:.1f}s. Wrote eval/LOOKUP.md and eval/lookup_results.json")


if __name__ == "__main__":
    main()
