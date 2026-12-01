"""Material lookup recall: tune on fixture 01, report on fixture 02. No API calls.

    python3.11 -m eval.material_lookup_eval     # writes eval/LOOKUP_MATERIAL.md + eval/material_lookup_results.json

Truth material = data/block_shapes.json material of the labelled block (tuff_brick_stairs -> tuff_bricks).
Recall@k = the true material is among the top k materials.

Grid (fixture 01 only): blend weight w_colour x margin x max shift x rotations/mirror on or off, for
two face sets: "all" (every distinct face of the material and its shape variants) and "base" (the
material block's stored side face only). Selection key: recall@10, then @5, then @1 (the pipeline
shows the model the lookup's top 10).
For context the old per-block colour lookup (condition D) is rescored at material level.
"""
from __future__ import annotations

import itertools
import json
import time

import numpy as np

from app import lookup, matlookup, pattern, shapes
from app.config import REPO_ROOT
from eval.run import load_tiles, tile_image

FIX1, FIX2 = "fixture_a3_groundtruth_01", "fixture_a3_groundtruth_02"
KS = (1, 5, 10)
W_GRID = (0.0, 0.2, 0.35, 0.5, 0.65, 0.8, 1.0)
MARGINS = (1.0, 2.0, 3.0, 4.0)
SHIFTS = (2.0, 3.0)
DIHEDRAL = (False, True)
# PR #3's spec asked the pattern score to try the 4 rotations and mirroring, so this (PR #3) tuning only considered
# settings with them on; "no rotations/mirror" stays in the ablation rows. PR #4 turned them off in the app
# (app/matlookup.py PARAMS; check in eval/RESULTS_V4.md). LOOKUP_MATERIAL.md is the PR #3 record.
REQUIRE_DIHEDRAL = True
OUT_MD = REPO_ROOT / "eval" / "LOOKUP_MATERIAL.md"
OUT_JSON = REPO_ROOT / "eval" / "material_lookup_results.json"


def recall(ranked: list[list[str]], truths: list[str]) -> dict:
    return {f"@{k}": sum(t in r[:k] for r, t in zip(ranked, truths)) / len(truths) for k in KS}


def key(r: dict) -> tuple:
    return (r["@10"], r["@5"], r["@1"])


def pct(x) -> str:
    return f"{100 * x:.1f}%"


def main() -> None:
    t0 = time.time()
    tiles = load_tiles()
    for t in tiles:
        t["mat"] = shapes.material_of(t["truth"])
    idx = matlookup.index("all")
    base_mask = np.array([f["block_id"] == f["material"] and f["face"] == _selected(f["block_id"])
                          for f in idx.faces])
    assert base_mask.sum() == len(idx.materials), (base_mask.sum(), len(idx.materials))
    p0 = matlookup.PARAMS

    # Per tile: colour per margin, pattern per (margin, shift, dihedral). Pattern for every shift limit
    # comes from one match() call per limit.
    feats = []
    for i, t in enumerate(tiles):
        crop = tile_image(t)
        f = {"colour": {}, "pattern": {}, "sym": {}}
        for m in MARGINS:
            q = matlookup.colour_query(crop, m)      # the app's own query builder
            f["colour"][m] = matlookup.colour_dist(q, idx, p0["l_weight"], p0["hist_weight"], p0["gain_max"])
            ql = pattern.query_lum(crop, p0["sub"], p0["resize"])
            for s, d in itertools.product(SHIFTS, DIHEDRAL):
                r = pattern.match(ql, idx.bank(p0["sub"], d), m, s)
                f["pattern"][(m, s, d)] = 1.0 - r.score
                f["sym"][(m, s, d)] = r.sym
        f["colour_only"] = matlookup.colour_dist(matlookup.fallback_query(crop), idx,
                                                 p0["l_weight"], p0["hist_weight"], p0["gain_max"])
        feats.append(f)
        if i % 24 == 0:
            print(f"features {i}/{len(tiles)}  {time.time() - t0:.0f}s")

    def ranked(f, mask, m, s, d, w):
        col, pat = f["colour"][m][mask], f["pattern"][(m, s, d)][mask]
        sc = w * col / np.median(col) + (1 - w) * pat / np.median(pat)
        return _rank(sc, idx, mask)

    def run(tiles_, feats_, mask, m, s, d, w):
        return recall([ranked(f, mask, m, s, d, w) for f in feats_], [t["mat"] for t in tiles_])

    f1 = [i for i, t in enumerate(tiles) if t["fixture"] == FIX1]
    f2 = [i for i, t in enumerate(tiles) if t["fixture"] == FIX2]
    sub = lambda ids: ([tiles[i] for i in ids], [feats[i] for i in ids])  # noqa: E731
    T1, F1 = sub(f1)
    T2, F2 = sub(f2)
    allmask = np.ones(len(idx.faces), bool)

    grid, best = [], {}
    for faces, mask in (("all", allmask), ("base", base_mask)):
        for m, s, d, w in itertools.product(MARGINS, SHIFTS, DIHEDRAL, W_GRID):
            r1 = run(T1, F1, mask, m, s, d, w)
            row = {"faces": faces, "margin": m, "max_shift": s, "dihedral": d, "w_colour": w, "fixture_01": r1}
            grid.append(row)
            if d != REQUIRE_DIHEDRAL:
                continue
            if faces not in best or key(r1) > key(best[faces]["fixture_01"]):
                best[faces] = row
    for faces, mask in (("all", allmask), ("base", base_mask)):
        b = best[faces]
        b["fixture_02"] = run(T2, F2, mask, b["margin"], b["max_shift"], b["dihedral"], b["w_colour"])
    # The other face set at the chosen "all" settings (the with/without-faces comparison at equal settings).
    ba = best["all"]
    same = {fx: run(T, F, base_mask, ba["margin"], ba["max_shift"], ba["dihedral"], ba["w_colour"])
            for fx, T, F in (("fixture_01", T1, F1), ("fixture_02", T2, F2))}
    # Ablations at the chosen settings, fixture 01 and 02.
    abl = {}
    for name, ch in (("colour only (w=1)", {"w_colour": 1.0}), ("pattern only (w=0)", {"w_colour": 0.0}),
                     ("no rotations/mirror", {"dihedral": False}), ("rotations/mirror", {"dihedral": True})):
        c = {**ba, **ch}
        abl[name] = {fx: run(T, F, allmask, c["margin"], c["max_shift"], c["dihedral"], c["w_colour"])
                     for fx, T, F in (("fixture_01", T1, F1), ("fixture_02", T2, F2))}
    abl["colour only, every pixel of the box (fallback)"] = {
        fx: recall([_rank(f["colour_only"], idx, allmask) for f in F], [t["mat"] for t in T])
        for fx, T, F in (("fixture_01", T1, F1), ("fixture_02", T2, F2))}
    # Old per-block colour lookup (condition D), rescored at material level.
    old = {}
    for fx, T in (("fixture_01", T1), ("fixture_02", T2)):
        rk = []
        for t in T:
            seen = []
            for b, _ in lookup.rank(lookup.distances(tile_image(t)), dedupe=False):
                m = shapes.material_of(b)
                if m not in seen:
                    seen.append(m)
                if len(seen) >= max(KS):
                    break
            rk.append(seen)
        old[fx] = recall(rk, [t["mat"] for t in T])
    # Which face matched, when the true material is top-1 (chosen settings).
    matched = {}
    for f, t in zip(feats, tiles):
        col, pat = f["colour"][ba["margin"]], f["pattern"][(ba["margin"], ba["max_shift"], ba["dihedral"])]
        sc = ba["w_colour"] * col / np.median(col) + (1 - ba["w_colour"]) * pat / np.median(pat)
        top = matlookup.rank_materials(sc, idx, 1)[0]
        if top[0] == t["mat"]:
            lab = idx.faces[top[2]]["label"]
            matched[lab] = matched.get(lab, 0) + 1
    syms = {}
    for f, t in zip(feats, tiles):
        if not ba["dihedral"]:
            break
        rows = [i for i, x in enumerate(idx.faces) if x["material"] == t["mat"]]
        pat = f["pattern"][(ba["margin"], ba["max_shift"], True)]
        i = min(rows, key=lambda r: pat[r])
        if pat[i] < 0.5:
            n = pattern.DIHEDRAL_NAMES[f["sym"][(ba["margin"], ba["max_shift"], True)][i]]
            syms[n] = syms.get(n, 0) + 1

    # End-to-end check: the app's own lookup_materials() with the chosen settings gives the same recall.
    chosen = {"w_colour": ba["w_colour"], "margin": ba["margin"], "max_shift": ba["max_shift"], "dihedral": ba["dihedral"]}
    app_check = {}
    for fx, T in (("fixture_01", T1), ("fixture_02", T2)):
        rk = [[x["material"] for x in matlookup.lookup_materials(tile_image(t), k=max(KS), params=chosen)["top"]] for t in T]
        app_check[fx] = recall(rk, [t["mat"] for t in T])
    assert app_check["fixture_01"] == ba["fixture_01"] and app_check["fixture_02"] == ba["fixture_02"], (app_check, ba)
    payload = {"selection": "fixture 01, by recall@10 then @5 then @1, among settings with rotations + mirror on", "best": best,
               "app_lookup_materials_check": app_check,
               "base_faces_at_all_settings": same, "ablations": abl, "old_condition_D_at_material_level": old,
               "matched_face_when_top1_right": matched, "true_material_best_symmetry_ncc_above_0.5": syms,
               "n_faces": {"all": int(allmask.sum()), "base": int(base_mask.sum())},
               "grid_fixture_01": grid, "seconds": round(time.time() - t0, 1)}
    OUT_JSON.write_text(json.dumps(payload, indent=1))
    write_md(payload)
    print(f"done in {time.time() - t0:.0f}s")
    for fs in ("all", "base"):
        b = best[fs]
        print(fs, {k: b[k] for k in ("margin", "max_shift", "dihedral", "w_colour")}, "01", b["fixture_01"], "02", b["fixture_02"])
    print("base at 'all' settings", same)
    print("old D at material level", old)
    for k, v in abl.items():
        print(k, v)
    print("matched face", matched, "symmetry", syms)


def _selected(bid: str) -> str:
    return next(f["name"] for f in matlookup._blocks_json()[bid] if f["selected"])


def _rank(score: np.ndarray, idx, mask) -> list[str]:
    full = np.full(len(idx.faces), np.inf)
    full[mask] = score
    return [m for m, _, _ in matlookup.rank_materials(full, idx, max(KS))]


def write_md(p: dict) -> None:
    b, bb = p["best"]["all"], p["best"]["base"]

    def row(name, r1, r2):
        return f"| {name} | {pct(r1['@1'])} | {pct(r1['@5'])} | {pct(r1['@10'])} | {pct(r2['@1'])} | {pct(r2['@5'])} | {pct(r2['@10'])} |"

    L = ["# Material lookup recall", "",
         "Generated by `python -m eval.material_lookup_eval` (no API calls). Recall@k = the labelled block's "
         "material (`data/block_shapes.json`) is in the top k materials. 96 tiles per fixture, one side face each. "
         f"Settings chosen on **fixture 01 only**, {p['selection'].split(', ', 1)[1]}; fixture 02 is held out.", "",
         f"Chosen (face set \"all\"): colour weight **{b['w_colour']}**, margin **{b['margin']:g} texels**, shift up to "
         f"**{b['max_shift']:g} texels**, rotations + mirror **{'on' if b['dihedral'] else 'off'}**.", "",
         "| Lookup | 01 @1 | 01 @5 | 01 @10 | 02 @1 | 02 @5 | 02 @10 |", "|---|---|---|---|---|---|---|",
         row(f"**colour + pattern, every face ({p['n_faces']['all']} face textures)**", b["fixture_01"], b["fixture_02"]),
         row(f"colour + pattern, stored side face only ({p['n_faces']['base']}), same settings",
             p["base_faces_at_all_settings"]["fixture_01"], p["base_faces_at_all_settings"]["fixture_02"]),
         row(f"colour + pattern, stored side face only, tuned separately (w {bb['w_colour']}, margin {bb['margin']:g}, "
             f"shift {bb['max_shift']:g}, rot {'on' if bb['dihedral'] else 'off'})", bb["fixture_01"], bb["fixture_02"]),
         ]
    for name, r in p["ablations"].items():
        L.append(row(f"every face, {name}", r["fixture_01"], r["fixture_02"]))
    o = p["old_condition_D_at_material_level"]
    L.append(row("old per-block colour lookup (condition D), rescored per material", o["fixture_01"], o["fixture_02"]))
    a, z = p["best"]["all"], p["base_faces_at_all_settings"]

    def d(fx, k):
        return f"{100 * (a[fx][k] - z[fx][k]):+.1f}"
    L += ["", "**What the extra faces do here, and what cannot be measured.** Both walls show one side of each block, "
          "never a top or bottom, so the main reason for the extra faces (top views, door and trapdoor textures) is "
          "not measured by these fixtures. On these walls, every face versus the stored face only, same settings: "
          f"fixture 01 @1 {d('fixture_01', '@1')}, @10 {d('fixture_01', '@10')} points; fixture 02 @1 {d('fixture_02', '@1')}, "
          f"@10 {d('fixture_02', '@10')} points. The extra faces add distractors (lower @1) and can rescue the few "
          "blocks whose visible side is not the stored face (observer, crafting table, cartography table in "
          "`eval/PIXEL.md`); per-tile attribution was not recorded.", "",
          f"Face that matched when the top-1 material was right (chosen settings, 192 tiles): "
          + ", ".join(f"{k} {v}" for k, v in sorted(p["matched_face_when_top1_right"].items(), key=lambda kv: -kv[1])) + ".", ""]
    if p["true_material_best_symmetry_ncc_above_0.5"]:
        L += ["Best symmetry for the true material's face, where its pattern matched clearly (1 - NCC < 0.5): "
              + ", ".join(f"{k} {v}" for k, v in sorted(p["true_material_best_symmetry_ncc_above_0.5"].items(), key=lambda kv: -kv[1])) + ".", ""]
    (OUT_MD).write_text("\n".join(L))


if __name__ == "__main__":
    main()
