"""Eval for PR #4: methods F, H and H3 with the foreground mask, lighting correction, shape examples and pattern
symmetries as options. Model responses are cached in cache/responses, so a rerun only pays for new calls.

    python -m eval.run_v4 F --light auto --sets night            # smoke test (10 boxes), projection, full run
    python -m eval.run_v4 F --light cal --sets night --smoke-only
    python -m eval.run_v4 report                                  # no API calls: rebuild eval/RESULTS_V4.md

Options (each condition is stored under a key built from them):
    --light none|auto|cal   no correction / auto-exposure (app/light.py) / auto-exposure + one calibration click
                            (night wall only: the polished_tuff cube cell, which is then left out of scoring)
    --examples 0|1          call 1 with the labelled shape examples (item 3)
    --rot 0|1               pattern score tries the 4 rotations and their mirror images
    --mask 0|1              foreground mask in the lookup (0 = the PR #3 lookup)
Sets: fixture01, fixture02, plain, night (default: all four).

Stored per box: numbers and block IDs only (no reason sentences): eval/results_v4.json.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter, defaultdict

from PIL import Image

from app import light, shapes
from app.client import BudgetExceeded, ModelClient, ModelError, PRICES
from app.config import REPO_ROOT, ConfigError
from app.pipeline import MODELS, identify_box
from eval.equivalences import same_look, same_visible_texture
from eval.run import pct, sum_usage
from eval.run_fg import EFFORT, FIX1, FIX2, gt_tiles, image, same_shape, tkey, wall_tiles

OUT_JSON = REPO_ROOT / "eval" / "results_v4.json"
SET_NAMES = {"fixture01": FIX1, "fixture02": FIX2, "plain": "shape_wall_plain", "night": "shape_wall_night"}
CAL_SET, CAL_CELL = "shape_wall_night", (0, 0)      # (row, col) of the polished_tuff cube cell
CAL_BLOCK = "polished_tuff"


def cond_key(method: str, light_mode: str = "auto", examples: int = 1, rot: int = 0, mask: int = 1) -> str:
    return f"{method}|light={light_mode}|ex={examples}|rot={rot}|mask={mask}"


def parse_key(key: str) -> dict:
    method, *rest = key.split("|")
    d = dict(x.split("=") for x in rest)
    return {"method": method, "light": d["light"], "examples": int(d["ex"]), "rot": int(d["rot"]), "mask": int(d["mask"])}


def tiles_for(sets: list[str]) -> dict[str, list[dict]]:
    gt, walls = gt_tiles(), wall_tiles()
    out = {}
    for s in sets:
        name = SET_NAMES[s]
        out[name] = [t for t in gt if t["fixture"] == name] if name in (FIX1, FIX2) else walls.get(name, [])
    return out


def is_cal_cell(t: dict) -> bool:
    return t["set"] == CAL_SET and (t["row"], t["col"]) == CAL_CELL


_corr: dict[tuple[str, str], light.Correction] = {}


def correction_for(t: dict, mode: str) -> light.Correction:
    """One correction per screenshot (never per box)."""
    k = (t["screenshot"], mode)
    if k not in _corr:
        img = image(t)
        if mode == "none":
            _corr[k] = light.Correction()
        elif mode == "auto":
            _corr[k] = light.Correction(light.exposure_gain(img))
        elif mode == "cal":
            if t["set"] != CAL_SET:
                raise ValueError("--light cal is defined for the night wall only")
            cell = next(c for c in wall_tiles()[CAL_SET] if (c["row"], c["col"]) == CAL_CELL)
            assert cell["truth"] == CAL_BLOCK, cell
            _corr[k] = light.calibration(img, cell["box"], CAL_BLOCK)
        else:
            raise ValueError(mode)
    return _corr[k]


USAGE_KEYS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def compact(res: dict, cost: dict) -> dict:
    """Numbers and block IDs only. Not stored: the options shown to call 2 (= lookup top 10 + call 1's guesses), the
    correction (the same for every box of a screenshot) and any reason text. usage = [in, out, cache write, cache read]."""
    u = sum_usage(cost["usage"])
    return {"block_id": res["block_id"], "exact": res["exact"], "material": res["material"],
            "materials_top3": [[m["material"], m.get("confidence"), m.get("distance")] for m in res["materials_top3"]],
            "shape": res["shape"], "shape_confidence": res["shape_confidence"],
            "model_guesses": [[m["material"], m["confidence"]] for m in res["model_guesses"]],
            "material_call": res["material_call"],
            "lookup_top10": [[x["material"], x["distance"]] for x in res["lookup"]["top"]],
            "mask_fill": res["mask_fill"], "block_luma": res["block_luma"],
            "cost": cost["cost"], "cost_at_call": cost["cost_at_call"], "usage": [u[k] for k in USAGE_KEYS]}


async def run(client: ModelClient, tiles: list[dict], key: str, store: dict) -> None:
    c = parse_key(key)

    async def one(t):
        k = tkey(t)
        if k in store:
            return
        try:
            res, cost = await identify_box(client, image(t), t["box"], c["method"], EFFORT,
                                           correction=correction_for(t, c["light"]), mask=bool(c["mask"]),
                                           **extra_kwargs(c))
        except BudgetExceeded:
            raise
        except ModelError as e:
            store[k] = {"error": str(e), "cost": 0.0, "cost_at_call": 0.0}
            return
        store[k] = compact(res, cost)
    todo = [t for t in tiles if tkey(t) not in store]
    if todo:   # one call first, so the prompt cache is written once, not by every concurrent call
        await one(todo[0])
    await asyncio.gather(*(one(t) for t in todo[1:]))


def extra_kwargs(c: dict) -> dict:
    """Options added by later items (shape examples, pattern symmetries), passed only when the pipeline has them."""
    import inspect
    params = inspect.signature(identify_box).parameters
    out = {}
    # Before an option exists the pipeline behaves as examples=0 and rot=1; refuse a key that says otherwise.
    for name, before in (("examples", 0), ("rot", 1)):
        if name in params:
            out[name] = bool(c[name])
        elif c[name] != before:
            raise SystemExit(f"The pipeline has no '{name}' option yet; run with --{name} {before}.")
    return out


# ---------- scoring ----------

def score(tiles: list[dict], store: dict) -> dict:
    rs = [(t, store.get(tkey(t), {"error": "not run"})) for t in tiles]
    n = len(rs)
    ok = [(t, r) for t, r in rs if "error" not in r]
    out = {"n": n, "errors": n - len(ok)}
    out["exact"] = sum(r["block_id"] == t["truth"] for t, r in ok) / n
    out["exact_li"] = sum(same_look(r["block_id"], t["truth"]) for t, r in ok) / n
    out["exact_tex"] = sum(same_visible_texture(r["block_id"], t["truth"]) for t, r in ok) / n
    out["material"] = sum(r["material"] == t["material"] for t, r in ok) / n
    out["material_top3"] = sum(any(m[0] == t["material"] for m in r["materials_top3"]) for t, r in ok) / n
    out["shape"] = sum(same_shape(r["shape"], t["shape"]) for t, r in ok) / n
    out["cost_usd"] = sum(r.get("cost_at_call", 0.0) for _, r in rs)
    out["cost_per_box"] = out["cost_usd"] / n if n else 0.0
    out["material_calls"] = sum(bool(r.get("material_call")) for _, r in ok)
    return out


def breakdown(tiles: list[dict], store: dict, field: str = "shape") -> dict:
    groups = defaultdict(list)
    for t in tiles:
        groups[t[field]].append(t)
    out = {}
    for g, ts in sorted(groups.items()):
        ok = [(t, store[tkey(t)]) for t in ts if "error" not in store.get(tkey(t), {"error": 1})]
        n = len(ts)
        out[g] = {"n": n, "material": sum(r["material"] == t["material"] for t, r in ok) / n,
                  "shape": sum(same_shape(r["shape"], t["shape"]) for t, r in ok) / n,
                  "exact": sum(r["block_id"] == t["truth"] for t, r in ok) / n,
                  "shapes_said": dict(Counter(r["shape"] for _, r in ok))}
    return out


def load() -> dict:
    return json.loads(OUT_JSON.read_text()) if OUT_JSON.is_file() else {"by_condition": {}}


def save(payload: dict) -> None:
    OUT_JSON.write_text(json.dumps(payload, separators=(",", ":")))


# ---------- main ----------

async def main(a) -> int:
    if a.method == "report":
        from eval.report_v4 import write
        write(load())
        return 0
    key = cond_key(a.method, a.light, a.examples, a.rot, a.mask)
    model = MODELS[a.method]
    sets = tiles_for(a.sets)
    if a.light == "cal":
        sets = {k: v for k, v in sets.items() if k == CAL_SET}
    client = ModelClient()
    payload = load()
    store = payload["by_condition"].setdefault(key, {})
    all_tiles = [t for ts in sets.values() for t in ts]
    print(f"{key} = {model}, effort {EFFORT}. Sets: " + ", ".join(f"{k} ({len(v)})" for k, v in sets.items()))
    print(client.spend.summary())
    smoke = all_tiles[::max(1, len(all_tiles) // 10)][:10]
    before = client.spend.read()["total_usd"]
    await run(client, smoke, key, store)
    save(payload)
    spent = client.spend.read()["total_usd"] - before
    new = [t for t in smoke if store[tkey(t)].get("cost", 0) > 0]
    per_box = spent / max(1, len(new)) if new else sum(store[tkey(t)].get("cost_at_call", 0) for t in smoke) / len(smoke)
    todo = [t for t in all_tiles if tkey(t) not in store]
    projected = per_box * len(todo)
    room = client.spend.ceiling - client.spend.read()["total_usd"]
    errs = sum("error" in store[tkey(t)] for t in smoke)
    print(f"Smoke test ({len(smoke)} boxes, {len(new)} needed new calls): ${spent:.4f} new spend, {errs} errors. "
          f"Projected for the {len(todo)} remaining boxes: ${projected:.4f} (at ${per_box:.5f} per box). Room left ${room:.4f}.")
    for t in smoke[:3]:
        r = store[tkey(t)]
        print(f"  {t['truth']}: -> {r.get('block_id')} (material {r.get('material')}, shape {r.get('shape')}) {r.get('error', '')}")
    if a.smoke_only:
        return 0
    if projected > room * 0.9:
        print("STOP: the projected cost does not fit the remaining budget with a 10% margin.")
        return 2
    t0 = time.time()
    await run(client, all_tiles, key, store)
    save(payload)
    print(f"Done in {time.time() - t0:.0f}s. {client.spend.summary()}")
    for name, ts in sets.items():
        if a.light == "cal" or name == CAL_SET:
            ts = [t for t in ts if not is_cal_cell(t)]
        r = score(ts, store)
        print(f"{name} ({r['n']}): exact {pct(r['exact'])}, material {pct(r['material'])}, shape {pct(r['shape'])}, "
              f"errors {r['errors']}, cost per box ${r['cost_per_box']:.5f}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("method", choices=["F", "H", "H3", "report"])
    ap.add_argument("--light", default="auto", choices=["none", "auto", "cal"])
    ap.add_argument("--examples", type=int, default=1, choices=[0, 1])
    ap.add_argument("--rot", type=int, default=0, choices=[0, 1])
    ap.add_argument("--mask", type=int, default=1, choices=[0, 1])
    ap.add_argument("--sets", nargs="+", default=list(SET_NAMES), choices=list(SET_NAMES))
    ap.add_argument("--smoke-only", action="store_true")
    a = ap.parse_args()
    assert set(MODELS.values()) <= set(PRICES), "every eval model needs a price"
    try:
        sys.exit(asyncio.run(main(a)))
    except (ConfigError, BudgetExceeded) as e:
        print(f"STOPPED: {e}")
        sys.exit(1)
