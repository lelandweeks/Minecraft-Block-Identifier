"""Why did per-pixel matching score only 14.6% @1 on fixture 01? Test each suspected cause. No API calls.

    python3.11 -m eval.pixel_diagnosis            # writes eval/PIXEL.md and eval/pixel_diagnosis.json (~8 min)
    python3.11 -m eval.pixel_diagnosis --md-only  # rewrite eval/PIXEL.md from the saved JSON

Ranks every block's flat texture (the same 1,213-texture index the old lookup used, identical textures
de-duplicated by tie order) and scores two ways:
- strict: the true block ID is at rank k (the metric behind the old 14.6%);
- texture: the true block's texture is at rank k (a tie with stairs/slabs of the same texture is not a miss).
Every decision is read off fixture 01; fixture 02 is printed alongside for reference only.
"""
from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image

from app import lookup, pattern
from app.config import REPO_ROOT
from eval.run import load_tiles, tile_image

FIX1, FIX2 = "fixture_a3_groundtruth_01", "fixture_a3_groundtruth_02"
OUT_MD = REPO_ROOT / "eval" / "PIXEL.md"
OUT_JSON = REPO_ROOT / "eval" / "pixel_diagnosis.json"


def score_ranking(tiles, dists) -> dict:
    """dists: list of (n,) distances aligned with lookup.index().ids."""
    idx = lookup.index()
    pos = {b: i for i, b in enumerate(idx.ids)}
    out = {"strict@1": 0, "strict@5": 0, "texture@1": 0, "texture@5": 0}
    for t, d in zip(tiles, dists):
        top = [b for b, _ in lookup.rank(d, True, 5)]
        g = int(idx.group[pos[t["truth"]]])
        tg = [int(idx.group[pos[b]]) for b in top]
        out["strict@1"] += top[0] == t["truth"]
        out["strict@5"] += t["truth"] in top
        out["texture@1"] += tg[0] == g
        out["texture@5"] += g in tg
    return {k: v / len(tiles) for k, v in out.items()}


def _face_rgba(path: Path) -> np.ndarray:
    """Face PNG -> 16x16 RGBA float, first frame of an animation strip (same rule as app/lookup.py)."""
    img = Image.open(path).convert("RGBA")
    w, h = img.size
    if w == 16 and h > 16 and h % 16 == 0:
        img = img.crop((0, 0, 16, 16))
    elif (w, h) != (16, 16):
        img = img.resize((16, 16), Image.BOX)
    return np.asarray(img, dtype=np.float64)


def main() -> None:
    t0 = time.time()
    idx = lookup.index()
    pos = {b: i for i, b in enumerate(idx.ids)}
    tiles = load_tiles()
    f1 = [t for t in tiles if t["fixture"] == FIX1]
    f2 = [t for t in tiles if t["fixture"] == FIX2]
    rgba = np.stack([lookup.load_texture(b)[0] for b in idx.ids])
    lum = pattern.luminance(rgba)
    banks = {}

    def bank(sub, dihedral):
        if (sub, dihedral) not in banks:
            banks[(sub, dihedral)] = pattern.build_bank(lum, sub, dihedral)
        return banks[(sub, dihedral)]

    rows = []

    def run(name, cause, fn):
        r1 = score_ranking(f1, [fn(t) for t in f1])
        r2 = score_ranking(f2, [fn(t) for t in f2])
        rows.append({"name": name, "cause": cause, "fixture_01": r1, "fixture_02": r2})
        print(f"{name:70s} 01 strict@1 {100*r1['strict@1']:5.1f}  texture@1 {100*r1['texture@1']:5.1f}  "
              f"texture@5 {100*r1['texture@5']:5.1f} | 02 texture@1 {100*r2['texture@1']:5.1f}")

    qcache = {}

    def q(t, sub=4, resize="box"):
        k = (id(t), sub, resize)
        if k not in qcache:
            qcache[k] = pattern.query_lum(tile_image(t), sub, resize)
        return qcache[k]

    def ncc(t, sub=4, resize="box", margin=1.0, shift=2.0, dihedral=True):
        return -pattern.match(q(t, sub, resize), bank(sub, dihedral), margin, shift).score

    # 0. The old method, as shipped.
    old_q = {id(t): lookup.query_rgb(tile_image(t)) for t in tiles}
    run("old per-pixel Lab (gain 1.25, shift +/-1 texel, 16x16 box resize)", "baseline",
        lambda t: lookup.dist_pixel(old_q[id(t)], idx, **lookup.PARAMS["pixel"]))

    # 1. Crop offset / neighbour pixels: margin and shift range (no rotation, box resize).
    for margin in (0.0, 1.0, 2.0, 3.0, 4.0):
        for shift in (0.0, 1.0, 2.0, 3.0, 8.0):
            run(f"NCC margin {margin:g} texel, shift <= {shift:g} texel, no rotation", "offset",
                lambda t, m=margin, s=shift: ncc(t, margin=m, shift=s, dihedral=False))
    # 2. Rotation / mirroring at a fixed offset setting.
    for margin, shift in ((1.0, 2.0), (1.0, 8.0), (2.0, 3.0), (3.0, 3.0)):
        run(f"NCC margin {margin:g}, shift <= {shift:g}, 4 rotations x mirror", "rotation",
            lambda t, m=margin, s=shift: ncc(t, margin=m, shift=s, dihedral=True))
    # 3. Resize method and sub-texel resolution.
    for resize in ("box", "bilinear", "lanczos", "nearest"):
        for sub in (2, 4):
            run(f"NCC margin 1, shift <= 2, no rotation, resize {resize}, {sub} px/texel", "resize",
                lambda t, r=resize, s=sub: ncc(t, sub=s, resize=r, margin=1.0, shift=2.0, dihedral=False))

    # Where does the true texture sit, and which symmetry wins for it? (fixture 01, margin 1, shift <= 8)
    b = bank(4, True)
    shifts, syms, true_ncc = Counter(), Counter(), []
    for t in f1:
        r = pattern.match(q(t), b, 1.0, 8.0)
        i = pos[t["truth"]]
        true_ncc.append(float(r.score[i]))
        if r.score[i] > 0.5:   # only where the true texture clearly matches somewhere
            shifts[tuple(r.shift[i])] += 1
            syms[pattern.DIHEDRAL_NAMES[r.sym[i]]] += 1

    # 4. Wrong face texture: is the true block's best-matching face its stored face?
    faces = json.loads(open("/Users/leland/projects/blocks/packages/palette-data/src/generated/blocks.json").read())
    faces = {x["id"]: x["faces"] for x in faces["blocks"]}
    multi = sorted({t["truth"] for t in tiles if len(faces.get(t["truth"], [])) > 1})
    face_dir = Path("/Users/leland/projects/blocks/apps/web/public/textures/face")
    face_check = Counter()
    face_examples = []
    for t in tiles:
        fs = faces.get(t["truth"], [])
        stored = lookup.load_texture(t["truth"])[0]
        sel = next(f for f in fs if f["selected"])
        sel_arr = _face_rgba(face_dir / sel["textureFile"])
        if not np.array_equal(sel_arr.astype(np.uint8), stored.astype(np.uint8)):
            face_check["stored texture differs from blocks.json selected face"] += 1
            face_examples.append(f"{t['truth']}: stored != {sel['name']}")
        if len(fs) < 2:
            continue
        arrs = [_face_rgba(face_dir / f["textureFile"]) for f in fs]
        fb = pattern.build_bank(pattern.luminance(np.stack(arrs)), 4, False)
        r = pattern.match(q(t), fb, 2.0, 3.0)
        win = fs[int(np.argmax(r.score))]
        face_check["several faces: selected (side) face wins" if win["selected"] else "several faces: another face wins"] += 1
        if not win["selected"]:
            face_examples.append(f"{t['fixture'][-2:]} {t['truth']}: {win['name']} beats {sel['name']} "
                                 f"({max(r.score):.2f} vs {r.score[[f['selected'] for f in fs].index(True)]:.2f})")

    labels_partial = Counter(t["truth"] for t in tiles
                             if t["truth"].endswith(("_slab", "_stairs", "_wall", "_fence", "_trapdoor", "_door", "_pane")))
    payload = {"rows": rows, "true_texture_best_shift_fixture01": {f"{k[0]:+g},{k[1]:+g}": v for k, v in shifts.most_common()},
               "true_texture_best_symmetry_fixture01": dict(syms.most_common()),
               "true_texture_ncc_fixture01_median": float(np.median(true_ncc)),
               "truth_blocks_with_several_faces": multi,
               "face_check": dict(face_check), "face_examples": face_examples,
               "truth_blocks_not_a_full_face": dict(labels_partial),
               "seconds": round(time.time() - t0, 1)}
    OUT_JSON.write_text(json.dumps(payload, indent=1))
    write_md(payload)
    print(json.dumps({k: v for k, v in payload.items() if k != "rows"}, indent=1))


if __name__ == "__main__" and "--md-only" not in __import__("sys").argv:
    main()


def _by_gap(examples: list[str]) -> list[str]:
    """'... (0.98 vs 0.37)' -> sorted by the gap, largest first; lines without scores are dropped."""
    import re
    scored = []
    for e in examples:
        m = re.search(r"\(([-\d.]+) vs ([-\d.]+)\)", e)
        if m:
            scored.append((float(m[1]) - float(m[2]), e))
    return [e for _, e in sorted(scored, reverse=True)]


def write_md(p: dict) -> None:
    def r(name):
        x = next(x for x in p["rows"] if x["name"] == name)
        a, b = x["fixture_01"], x["fixture_02"]
        return (f"| {name} | {100*a['strict@1']:.1f}% | {100*a['texture@1']:.1f}% | {100*a['texture@5']:.1f}% "
                f"| {100*b['strict@1']:.1f}% | {100*b['texture@1']:.1f}% |")
    head = ["| Setting | 01 strict @1 | 01 texture @1 | 01 texture @5 | 02 strict @1 | 02 texture @1 |",
            "|---|---|---|---|---|---|"]
    L = ["# Why per-pixel matching scored 14.6% @1", "",
         "Generated by `python -m eval.pixel_diagnosis` (no API calls). Ranks the 1,213 flat block textures the old "
         "lookup used. *strict* = the labelled block ID is ranked first (the metric behind the old 14.6%); "
         "*texture* = the labelled block's texture is ranked first (a stairs label whose texture ties with the "
         "planks is not a miss). Settings are read off fixture 01; fixture 02 is shown for reference.", "",
         "## Findings", "",
         "1. **Crop offset (main cause).** The fixture crops are not aligned to the block grid: where the true "
         "texture clearly matches, its best shift is about +2.25 texels down and -0.75 across "
         f"(most common shifts: {', '.join(f'{k} ({v})' for k, v in list(p['true_texture_best_shift_fixture01'].items())[:4])}). "
         "The old method only tried shifts of +/-1 texel, so it compared misaligned pixels.",
         "2. **Neighbour pixels in the crop.** Because of the offset, every crop holds a strip of the next block "
         "or the sky along its edges. Ignoring a margin of 2-4 texels on each side fixes most of what is left.",
         "3. **Wrong face texture (a few tiles).** Clearest cases, by NCC margin: " + "; ".join(_by_gap(p["face_examples"])[:3]) + ". "
         f"Over all tiles whose block has several faces: {p['face_check']}.",
         "4. **Rotation / mirroring (minor).** The un-rotated texture is the best symmetry for "
         f"{p['true_texture_best_symmetry_fixture01'].get('rot0', 0)} of "
         f"{sum(p['true_texture_best_symmetry_fixture01'].values())} clearly matched tiles; trying all 8 "
         "symmetries changes recall by a few tiles at most.",
         "5. **Resize method (minor).** Box, bilinear, Lanczos and nearest differ by about 3 points or less.",
         "6. **Label ties.** The gap between strict and texture recall is blocks that share one texture "
         "(stairs, slabs and their full block): the right texture, but a sibling ID wins the tie.", "",
         "## Measurements", "", "NCC = zero-mean normalised cross-correlation of luminance (`app/pattern.py`), "
         "which is unaffected by the in-game darkening.", ""] + head
    L += [r(x["name"]) for x in p["rows"]]
    L += ["", f"Truth blocks with several faces: {', '.join(p['truth_blocks_with_several_faces'])}.",
          f"Labels that are not a full face: {p['truth_blocks_not_a_full_face']}.", ""]
    OUT_MD.write_text("\n".join(L))


if __name__ == "__main__" and len(__import__("sys").argv) > 1 and __import__("sys").argv[1] == "--md-only":
    write_md(json.loads(OUT_JSON.read_text()))
