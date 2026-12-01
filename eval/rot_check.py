"""Material recall of the app's lookup (mask + auto-exposure) with and without rotations and mirror images in the
pattern score. No API calls.

    python3.11 -m eval.rot_check      # writes eval/rot_check.json (shown in eval/RESULTS_V4.md)
"""
from __future__ import annotations

import json

from app import light, matlookup
from app.config import REPO_ROOT
from eval.mask_eval import tiles_by_set
from eval.run_fg import FIX1, FIX2, image

OUT = REPO_ROOT / "eval" / "rot_check.json"
KS = (1, 5, 10)


def main() -> None:
    sets = tiles_by_set()
    out = {}
    for s in (FIX1, FIX2, "shape_wall_plain"):
        ts = sets[s]
        corr = light.Correction(light.exposure_gain(image(ts[0])))
        out[s] = {}
        for rot in (True, False):
            rk = [[x["material"] for x in matlookup.lookup_materials(
                corr.apply(image(t).crop(tuple(int(round(v)) for v in t["box"]))), k=10,
                params={"dihedral": rot})["top"]] for t in ts]
            out[s]["with rotations" if rot else "without"] = {
                f"@{k}": sum(t["material"] in r[:k] for t, r in zip(ts, rk)) for k in KS} | {"n": len(ts)}
        print(s, out[s])
    OUT.write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
