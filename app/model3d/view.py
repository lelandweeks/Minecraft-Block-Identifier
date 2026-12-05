"""The 3D model as the page sees it: part states, the options shown per part, voxels, screenshots. No model calls.

PART STATES (the user's rule, chosen in PR #11 on boxes already used: both builds' labels were used in PRs #5-#10).
Each part with evidence has two guesses: the identify pipeline's (one run on the part's best evidence box) and the
reconstruction call's own block. Measured before the rule was applied, from the existing label check (no calls):
when the two agree (same block ID), the agreeing parts' labels were right 9 of 12 on the cherry blossom house and 4
of 5 on Crimson Hearth. The user's bar was 85% on both builds, so agreement does not make a part "likely right":
- no evidence: "unknown" (no guess);
- the builder picked a block: "confirmed" (the page sets it);
- the two guesses name different materials (app/shapes.material_of), or the box is too dark: "unsure";
- otherwise: "check this".
AGREE_LIKELY would make agreeing parts "likely right"; it stays False because the bar was not met.

OPTIONS. The pipeline's top 3 in order; the reconstruction's block is added as a fourth option, labelled "from the
whole-build view", when it is not among them. The first option is the guess the model is coloured by.

LARGE PARTS. A part that owns more than LARGE_PART blocks (after later parts overwrite it) gets the line "This part
may contain more than one block." (a part that large may hold several blocks; nothing was spent to check it).
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from app import shapes
from app.config import REPO_ROOT
from app.model3d import spec as S

AGREE_LIKELY = False
AGREEMENT_MEASURED = {"cherry": {"labels": 12, "right": 9}, "crimson": {"labels": 5, "right": 4}, "bar": 0.85}
LARGE_PART = 40
WHOLE_BUILD = "from the whole-build view"
MANY_BLOCKS = "This part may contain more than one block."
CAPTION = "This model is the AI's estimate of the build's shape. Unknown parts are not guessed."
SAVED_DIR = REPO_ROOT / "samples" / "model3d"
# Screenshots that were sent with a saved build by mistake: shown nowhere (they show no part of the build).
SENT_BY_MISTAKE = {"crimson": {"IMG_0628"}}


def part_state(p: S.Part) -> str:
    if not p.evidence:
        return "unknown"
    return guess_state(p.guess or {})


def guess_state(g: dict) -> str:
    """The state of a part with evidence, from its guess (also used for a part re-checked with the builder's
    corrections: app/main.py identify_box with whole_build)."""
    if g.get("state") == "unsure" and g.get("source") == "identify":   # too dark (one run: the only unsure cause)
        return "unsure"
    if g.get("source") != "identify":
        return "unsure"            # the pipeline could not run: only the reconstruction's guess is left
    a, b = g.get("block_id"), g.get("fallback_block_id")
    if a and b and shapes.material_of(a) != shapes.material_of(b):
        return "unsure"
    if AGREE_LIKELY and a and a == b:
        return "likely"
    return "check"


def options(p: S.Part) -> list[dict]:
    return guess_options(p.guess or {})


def guess_options(g: dict) -> list[dict]:
    out = [{"block_id": t["block_id"], "source": "identify", "label": ""} for t in g.get("top3") or []]
    fb = g.get("fallback_block_id")
    if fb and all(o["block_id"] != fb for o in out):
        out.append({"block_id": fb, "source": "whole-build", "label": WHOLE_BUILD})
    return out


def page_model(spec: S.BuildSpec, shot_keys: list[str | None], hidden_shots: set[int] = frozenset()) -> dict:
    """spec -> the page's model. shot_keys[k-1] = the page's key (sha256 of the file, first 16 hex) of screenshot k;
    a screenshot in hidden_shots (1-based) is dropped from views and evidence."""
    vox = S.voxels(spec)
    owned = [0] * len(spec.parts)
    for v in vox.values():
        owned[v.part] += 1
    parts = []
    for i, p in enumerate(spec.parts):
        ev = [{"shot": shot_keys[e.screenshot - 1], "box": e.box, "block": e.block}
              for e in p.evidence if e.screenshot not in hidden_shots and shot_keys[e.screenshot - 1]]
        g = p.guess or {}
        best = None
        if g.get("screenshot") and g["screenshot"] not in hidden_shots:
            best = {"shot": shot_keys[g["screenshot"] - 1], "box": g.get("box")}
        opts = options(p) if p.evidence else []
        if not opts and p.evidence and p.block_id:
            opts = [{"block_id": p.block_id, "source": "whole-build", "label": WHOLE_BUILD}]
        parts.append({
            "i": i, "name": p.name, "kind": p.shape.kind, "state": part_state(p), "options": opts,
            "blocks": owned[i], "many": owned[i] > LARGE_PART, "evidence": ev, "best": best,
            "score": g.get("score"), "source": g.get("source"),
            "whole_build": g.get("fallback_block_id") if p.evidence else None,   # the reconstruction's own block
            "pane": bool(p.block_id and (shapes.shape_of(p.block_id) == "pane" or p.block_id.endswith("_pane")
                                         or p.block_id == "iron_bars")),
        })
    xs = [k[0] for k in vox] or [0]
    ys = [k[1] for k in vox] or [0]
    zs = [k[2] for k in vox] or [0]
    return {"caption": CAPTION, "parts": parts,
            "voxels": [[x, y, z, v.part, v.form, v.facing, v.half] for (x, y, z), v in sorted(vox.items())],
            "bounds": [[min(xs), min(ys), min(zs)], [max(xs), max(ys), max(zs)]],
            "messages": {"many": MANY_BLOCKS, "whole_build": WHOLE_BUILD},
            "rule": {"agree_likely": AGREE_LIKELY, "measured": AGREEMENT_MEASURED, "large_part": LARGE_PART}}


# ---------- saved builds (samples/model3d/<build>/model.json from stage A; replayed in demo mode) ----------

def file_key(path: Path) -> str:
    """The page's key for a screenshot file and the server's screenshot id: sha256 of the bytes, first 16 hex."""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


@lru_cache(maxsize=8)
def _saved(build: str) -> tuple[S.BuildSpec, list[str | None], frozenset[int]] | None:
    p = SAVED_DIR / build / "model.json"
    if not p.is_file():
        return None
    d = json.loads(p.read_text())
    spec, _ = S.validate(d["spec"])
    keys, hidden = [], set()
    for k, name in enumerate(spec.screenshots, 1):
        f = REPO_ROOT / "samples" / f"real_{name}.png"
        if d.get("screenshot_keys"):   # a build made in the app
            keys.append(d["screenshot_keys"][k - 1])
        else:
            keys.append(file_key(f) if f.is_file() else None)
        if name in SENT_BY_MISTAKE.get(build, set()):
            hidden.add(k)
    return spec, keys, frozenset(hidden)


def saved_builds() -> list[str]:
    return sorted(p.parent.name for p in SAVED_DIR.glob("*/model.json"))


def match_saved(page_keys: list[str]) -> str | None:
    """The saved build whose screenshots (those not sent by mistake) are all in the page's project."""
    have = set(page_keys)
    for b in saved_builds():
        s = _saved(b)
        if s is None:
            continue
        _, keys, hidden = s
        need = {k for i, k in enumerate(keys, 1) if i not in hidden}
        if need and None not in need and need <= have:
            return b
    return None


def whole_build_blocks(page_keys: list[str], n_parts: int) -> list[str | None] | None:
    """For a model saved in a project before parts carried "whole_build": the reconstruction's block of each part,
    read from the saved build (samples/model3d/<build>/model.json) whose screenshots are exactly the project's and whose
    part count matches. None when there is no such build."""
    for b in saved_builds():
        s = _saved(b)
        if s is None:
            continue
        spec, keys, hidden = s
        mine = [k for i, k in enumerate(keys, 1) if i not in hidden]
        if sorted(mine) == sorted(page_keys) and len(spec.parts) == n_parts:
            return [(p.guess or {}).get("fallback_block_id") if p.evidence else None for p in spec.parts]
    return None


def saved_model(build: str) -> dict:
    spec, keys, hidden = _saved(build)
    out = page_model(spec, keys, set(hidden))
    out["saved"] = build
    out["hidden_screenshots"] = [spec.screenshots[k - 1] for k in sorted(hidden)]
    return out


# ---------- cost of a live build (measured on the two builds of PR #11) ----------
# Per screenshot, call 1: $0.036. Spec calls (call 2, 2 critiques): $0.94-$2.10 each. Rating: about $0.31-$0.34.
# Block guesses: $0.038 per part, up to 80 parts.
CALL1_USD, SPEC_CALL_USD, RATING_USD, GUESS_USD = 0.036, 1.75, 0.35, 0.038


def projected_usd(n_shots: int, rounds: int = 2, parts: int = S.MAX_PARTS) -> float:
    return round(n_shots * CALL1_USD + (1 + rounds) * SPEC_CALL_USD + RATING_USD + parts * GUESS_USD, 2)
