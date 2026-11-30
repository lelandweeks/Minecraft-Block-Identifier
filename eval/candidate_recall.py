"""How often the true block is in step 2's candidate set. No API calls.

    python -m eval.candidate_recall

New set = texture-lookup top 10 + Claude Haiku's own top 3 guesses (the first 3 candidates of the
step-1-style call stored in eval/results.json), de-duplicated, capped at 12. Compared with the v1 set
(step-1 candidates + look-alikes, which A, B and C used). Writes eval/CANDIDATES.md.
"""
from __future__ import annotations

import json
from collections import Counter

from app import assets, lookup
from app.verify import LOOKUP_CANDIDATES, candidate_set
from eval.equivalences import same_look
from eval.run import OUT_DIR, load_tiles, tile_image

FIXTURES = ("fixture_a3_groundtruth_01", "fixture_a3_groundtruth_02")


def main() -> None:
    base = {(t["fixture"], t["row"], t["col"]): t for t in json.loads((OUT_DIR / "results.json").read_text())["tiles"]}
    tiles = load_tiles()
    for t in tiles:
        s1 = base[(t["fixture"], t["row"], t["col"])]["step1_candidates"]
        lk = [b for b, _ in lookup.lookup(tile_image(t), k=LOOKUP_CANDIDATES)]
        t["sets"] = {
            "v1 set (step-1 candidates + look-alikes, used by A-C)": assets.select_references(s1) if s1 else [],
            "Haiku top 3 only": s1[:3],
            f"lookup top {LOOKUP_CANDIDATES} only": lk,
            "new set (lookup top 10 + Haiku top 3, max 12)": candidate_set(lk, s1),
        }
        t["src"] = ("both" if t["truth"] in lk and t["truth"] in s1[:3] else "lookup only" if t["truth"] in lk
                    else "Haiku only" if t["truth"] in s1[:3] else "neither")
    names = list(tiles[0]["sets"])
    L = ["# Step 2 candidate recall", "",
         "Share of tiles whose true block is among the options step 2 chooses from. No API calls: Haiku's "
         "top 3 are the first 3 candidates of the step-1-style call stored in `eval/results.json`. The lookup "
         "was tuned on fixture 01 (`eval/LOOKUP.md`), so fixture 02 is the fair column.", "",
         "| Candidate set | Mean size | Fixture 01 strict | Fixture 02 strict | All 192 strict | All 192 LI |",
         "|---|---|---|---|---|---|"]
    out = {}
    for name in names:
        row = {}
        for label, group in (("01", [t for t in tiles if t["fixture"] == FIXTURES[0]]),
                             ("02", [t for t in tiles if t["fixture"] == FIXTURES[1]]), ("all", tiles)):
            hits = sum(t["truth"] in t["sets"][name] for t in group)
            li = sum(any(same_look(b, t["truth"]) for b in t["sets"][name]) for t in group)
            row[label] = {"strict": hits, "look_identical": li, "n": len(group)}
        size = sum(len(t["sets"][name]) for t in tiles) / len(tiles)
        out[name] = {"mean_size": size, **row}
        f = lambda r, k="strict": f"{r[k]}/{r['n']} ({100 * r[k] / r['n']:.1f}%)"
        L.append(f"| {name} | {size:.1f} | {f(row['01'])} | {f(row['02'])} | {f(row['all'])} | {f(row['all'], 'look_identical')} |")
    src = Counter(t["src"] for t in tiles)
    L += ["", "Where the true block came from in the new set (strict, all 192 tiles; a block found by both "
          "sources counts once):", "", "| Source | Tiles |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in src.most_common()]
    cut = sum(1 for t in tiles if t["src"] != "neither"
              and t["truth"] not in t["sets"]["new set (lookup top 10 + Haiku top 3, max 12)"])
    L += ["", f"True block found by a source but dropped by the cap of 12: {cut} tiles.", ""]
    (OUT_DIR / "CANDIDATES.md").write_text("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main()
