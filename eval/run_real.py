"""Real-build scored test: boxes labelled on the /score page (samples/fixture_real_*.json, git-ignored).

Sets (eval/real_sets.py): `dev` = the 27 development boxes (all choices are made on these); `heldout` = every box on
any other screenshot (scored only for the old and the new default, once, after all choices).

    python -m eval.run_real                                              # the app default on the dev set
    python -m eval.run_real --model claude-opus-5-5 --effort high        # one configuration
    python -m eval.run_real --palette 1 --context 1 --options 20 --shape-filter 1 --sample 2
    python -m eval.run_real --light cal --model claude-opus-5-5          # + one calibration click per screenshot
    python -m eval.run_real --set heldout ...                            # item 7 only
    python -m eval.run_real report                                       # rebuild the reports, no API calls

A configuration = method, model, lighting, effort, palette pass, whole-screenshot context, number of material
options, lookup shape filter, and sample (0 = first answer; 1, 2, ... = independent re-asks of the same requests, for
votes). Every run first scores SMOKE boxes, prints the new spend and the projected cost of the rest, and stops if
the projection does not fit the room left under the ledger's ceiling (10% margin).

--light cal: per screenshot, one labelled cobblestone box (a full cube first, else any cobblestone shape), else an
andesite one, is the calibration click (app/light.py) and is left out of scoring.

Stored (eval/results/results_real.json for dev, eval/results/results_heldout.json for held-out): numbers and block IDs only.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time

from PIL import Image

from app import light
from app.client import PRICES, BudgetExceeded, ModelClient, ModelError
from app.config import REPO_ROOT, ConfigError, settings
from app.pipeline import METHOD, MODELS, N_OPTIONS, identify_box, palette_pass, unsure_rule
from eval.equivalences import same_look, same_visible_texture
from eval.real_sets import build2_boxes, dev_boxes, heldout_boxes
from eval.common import EFFORT, compact, pct, same_shape

OUT = {"dev": REPO_ROOT / "eval" / "results" / "results_real.json", "heldout": REPO_ROOT / "eval" / "results" / "results_heldout.json",
       "build2": REPO_ROOT / "eval" / "results" / "results_build2.json"}   # build2 = PR #9's held-out set (the second build)
SMOKE = 3
CAL_MATERIALS = ("cobblestone", "andesite")
SHORT = {"claude-haiku-5-5": "Haiku", "claude-sonnet-5-5": "Sonnet", "claude-opus-5-5": "Opus",
         "claude-fable-5-2": "Fable"}
# Settings beyond method/model/light, with the merged default; a key names only the ones that differ.
DEFAULTS = {"eff": EFFORT, "pal": 0, "ctx": 0, "opt": N_OPTIONS, "flt": 0, "s": 0}


def cond_key(method: str, model: str, light_mode: str = "auto", **kw) -> str:
    c = {**DEFAULTS, **kw}
    return f"{method}|{model}|light={light_mode}" + "".join(f"|{k}={c[k]}" for k in DEFAULTS if c[k] != DEFAULTS[k])


def parse_key(k: str) -> dict:
    method, model, *rest = k.split("|")
    d = dict(x.split("=") for x in rest)
    out = {"method": method, "model": model, "light": d.pop("light")}
    for name, default in DEFAULTS.items():
        v = d.get(name, default)
        out[name] = v if name == "eff" else int(v)
    return out


def label(k: str, with_sample: bool = False) -> str:
    c = parse_key(k)
    bits = [f"{c['method']} {SHORT.get(c['model'], c['model'])}"]
    if c["eff"] != DEFAULTS["eff"]:
        bits.append(f"effort {c['eff']}")
    if c["pal"]:
        bits.append("palette")
    if c["ctx"]:
        bits.append("screenshot context")
    if c["opt"] != DEFAULTS["opt"]:
        bits.append(f"{c['opt']} options")
    if c["flt"]:
        bits.append("shape filter")
    if c["light"] != "auto":
        bits.append("calibrated")
    if with_sample and c["s"]:
        bits.append(f"run {c['s'] + 1}")
    return ", ".join(bits)


def key(t: dict) -> str:
    return f"{t['fixture']}|{t['id']}|{','.join(map(str, t['box']))}|{t['truth']}"


def boxes(which: str = "dev") -> list[dict]:
    return dev_boxes() if which == "dev" else build2_boxes() if which == "build2" else heldout_boxes()


def cal_boxes(ts: list[dict]) -> dict[str, dict]:
    """Screenshot -> its calibration box (rule fixed before any calibrated result was seen)."""
    out = {}
    for f in sorted({t["fixture"] for t in ts}):
        mine = sorted((t for t in ts if t["fixture"] == f), key=lambda t: t["id"])
        pick = (next((t for m in CAL_MATERIALS for t in mine if t["material"] == m and t["shape"] == "cube"), None)
                or next((t for m in CAL_MATERIALS for t in mine if t["material"] == m), None))
        if pick:
            out[f] = pick
    return out


def cal_scored(ts: list[dict]) -> list[dict]:
    """The boxes of the calibration comparison: screenshots with a calibration box, minus that box."""
    cb = cal_boxes(ts)
    return [t for t in ts if t["fixture"] in cb and key(t) != key(cb[t["fixture"]])]


_imgs: dict = {}
_corr: dict = {}


def image(t: dict) -> Image.Image:
    if t["screenshot"] not in _imgs:
        _imgs[t["screenshot"]] = Image.open(t["screenshot"]).convert("RGB")
    return _imgs[t["screenshot"]]


def correction(t: dict, mode: str, ts: list[dict]) -> light.Correction:
    """One correction per screenshot (never per box)."""
    k = (t["screenshot"], mode)
    if k not in _corr:
        if mode == "auto":
            _corr[k] = light.Correction(light.exposure_gain(image(t)))
        else:
            cb = cal_boxes(ts)[t["fixture"]]
            _corr[k] = light.calibration(image(t), cb["box"], cb["truth"])
    return _corr[k]


def palette_key(c: dict) -> str:
    return f"{c['model']}|{c['eff']}|light={c['light']}"


async def palettes_for(client: ModelClient, ts: list[dict], c: dict, payload: dict, all_ts: list[dict]) -> dict:
    """Palette pass once per screenshot (sample 0 always: votes re-ask the boxes, not the palette)."""
    store = payload.setdefault("palettes", {}).setdefault(palette_key(c), {})
    out = {}
    for f in sorted({t["fixture"] for t in ts}):
        t = next(x for x in ts if x["fixture"] == f)
        img = correction(t, c["light"], all_ts).apply(image(t))
        try:
            pal, res = await palette_pass(client, img, c["model"], c["eff"])
        except ModelError as e:
            print(f"  palette pass failed for {f}: {e}; boxes of this screenshot run without a palette")
            store[f] = {"error": str(e), "ids": [], "cost_at_call": 0.0}
            out[f] = []
            continue
        store[f] = {"ids": [b["block_id"] for b in pal], "cost_at_call": res.cost_usd}
        out[f] = pal
    return out


async def run(client: ModelClient, ts: list[dict], cond: str, store: dict, all_ts: list[dict],
              pals: dict | None) -> None:
    c = parse_key(cond)

    async def one(t):
        k = key(t)
        if k in store:
            return
        try:
            res, cost = await identify_box(
                client, image(t), t["box"], c["method"], c["eff"], correction=correction(t, c["light"], all_ts),
                model=c["model"], palette=(pals or {}).get(t["fixture"]) or None, context=bool(c["ctx"]),
                n_options=c["opt"], shape_filter=bool(c["flt"]), sample=c["s"])
        except BudgetExceeded:
            raise
        except ModelError as e:
            store[k] = {"error": str(e), "cost": 0.0, "cost_at_call": 0.0}
            return
        store[k] = {**compact(res, cost), "unsure": res["unsure"],
                    "unsure_kinds": sorted({r.split(" (")[0] for r in res["unsure_reasons"]})}
    todo = [t for t in ts if key(t) not in store]
    if todo:   # one call first, so the prompt cache is written once
        await one(todo[0])
    await asyncio.gather(*(one(t) for t in todo[1:]))


# ---------- scoring ----------

def right(t: dict, r: dict) -> bool:
    return "error" not in r and r["block_id"] == t["truth"]


def palette_cost(payload: dict, cond: str, ts: list[dict]) -> float:
    c = parse_key(cond)
    if not c["pal"]:
        return 0.0
    store = payload.get("palettes", {}).get(palette_key(c), {})
    return sum(store.get(f, {}).get("cost_at_call", 0.0) for f in {t["fixture"] for t in ts})


def score(ts: list[dict], store: dict, extra_cost: float = 0.0) -> dict:
    rs = [(t, store.get(key(t), {"error": "not run"})) for t in ts]
    n = len(rs)
    ok = [(t, r) for t, r in rs if "error" not in r]
    wrong = [(t, r) for t, r in rs if not right(t, r)]
    flagged = [(t, r) for t, r in rs if "error" in r or r.get("unsure")]
    caught = [x for x in wrong if "error" in x[1] or x[1].get("unsure")]
    cost = sum(r.get("cost_at_call", 0.0) for _, r in rs) + extra_cost
    return {"n": n, "errors": n - len(ok),
            "material": sum(r["material"] == t["material"] for t, r in ok) / n,
            "material_top3": sum(any(m[0] == t["material"] for m in r["materials_top3"]) for t, r in ok) / n,
            "shape": sum(same_shape(r["shape"], t["shape"]) for t, r in ok) / n,
            "exact": sum(right(t, r) for t, r in ok) / n, "n_exact": sum(right(t, r) for t, r in ok),
            "exact_li": sum(same_look(r["block_id"], t["truth"]) for t, r in ok) / n,
            "exact_tex": sum(same_visible_texture(r["block_id"], t["truth"]) for t, r in ok) / n,
            "n_wrong": len(wrong), "n_caught": len(caught), "n_flagged": len(flagged),
            "wrong_caught": len(caught) / len(wrong) if wrong else None, "flag_rate": len(flagged) / n,
            "material_calls": sum(bool(r.get("material_call")) for _, r in ok),
            "cost_usd": cost, "cost_per_box": cost / n}


# ---------- main ----------

async def main(a) -> int:
    which = a.set
    path = OUT[which]
    payload = json.loads(path.read_text()) if path.is_file() else {}
    payload.setdefault("conditions", {})
    if a.method == "report":
        from eval.report_real import write
        write()
        return 0
    ts = boxes(which)
    if not ts:
        print(f"No boxes in the {which} set.")
        return 1
    method = (a.method or METHOD).upper()
    model = a.model or settings.app_model or MODELS.get(method, "")
    if method not in MODELS or model not in PRICES:
        print(f"Method must be one of {', '.join(MODELS)} and the model one of {', '.join(PRICES)}.")
        return 1
    cond = cond_key(method, model, a.light, eff=a.effort, pal=a.palette, ctx=a.context, opt=a.options,
                    flt=a.shape_filter, s=a.sample)
    c = parse_key(cond)
    run_ts = cal_scored(ts) if a.light == "cal" else ts
    client = ModelClient()
    store = payload["conditions"].setdefault(cond, {})
    print(f"[{which}] {cond} ({label(cond, True)}): {len(run_ts)} boxes on {len({t['fixture'] for t in run_ts})} "
          f"screenshot(s); unsure rule {unsure_rule(method, model)}.\n{client.spend.summary()}")
    smoke = run_ts[::max(1, len(run_ts) // SMOKE)][:SMOKE]
    before = client.spend.read()["total_usd"]
    pals = await palettes_for(client, smoke, c, payload, ts) if c["pal"] else None
    mid = client.spend.read()["total_usd"]
    await run(client, smoke, cond, store, ts, pals)
    path.write_text(json.dumps(payload, separators=(",", ":")))
    after = client.spend.read()
    pal_spent, box_spent = mid - before, after["total_usd"] - mid
    # Smoke boxes answered from the disk cache cost nothing now: project from what they cost when they were made.
    per_box = box_spent / len(smoke) if box_spent > 0 else (
        sum(store[key(t)].get("cost_at_call", 0.0) for t in smoke) / len(smoke))
    todo = [t for t in run_ts if key(t) not in store]
    shots_left = len({t["fixture"] for t in run_ts} - {t["fixture"] for t in smoke}) if c["pal"] else 0
    per_pal = (pal_spent / max(1, len({t["fixture"] for t in smoke})) if pal_spent > 0 else max(
        [v.get("cost_at_call", 0.0) for v in payload.get("palettes", {}).get(palette_key(c), {}).values()] or [0.0])
               ) if c["pal"] else 0.0
    projected = per_box * len(todo) + per_pal * shots_left
    m_room = client.spend.model_ceilings.get(model, float("inf")) - after["by_model"].get(model, {}).get("usd", 0.0)
    room = min(client.spend.ceiling - after["total_usd"], m_room)
    errs = [store[key(t)]["error"] for t in smoke if "error" in store[key(t)]]
    print(f"Smoke test: {len(smoke)} boxes, ${box_spent:.4f} new spend (${per_box:.5f} per box)"
          + (f", palette ${pal_spent:.4f} for {len({t['fixture'] for t in smoke})} screenshot(s)" if c["pal"] else "")
          + f", {len(errs)} errors. Projected for the other {len(todo)} boxes"
          + (f" and {shots_left} palette pass(es)" if shots_left else "") + f": ${projected:.4f}. Room left: ${room:.4f}.")
    for e in errs[:3]:
        print(f"  error: {e}")
    if a.smoke_only:
        return 0
    if errs and len(errs) == len(smoke):
        print("STOP: every smoke-test box failed.")
        return 2
    if projected > room * 0.9:
        print("STOP: the projected cost does not fit the remaining budget with a 10% margin.")
        return 2
    t0 = time.time()
    if c["pal"]:
        pals = await palettes_for(client, run_ts, c, payload, ts)
    await run(client, run_ts, cond, store, ts, pals)
    path.write_text(json.dumps(payload, separators=(",", ":")))
    if which == "dev":   # never print held-out scores before the run is finished and reported (item 7)
        r = score(run_ts, store, palette_cost(payload, cond, run_ts))
        print(f"Done in {time.time() - t0:.0f}s. {r['n']} boxes: material {pct(r['material'])}, shape {pct(r['shape'])}, "
              f"exact {pct(r['exact'])} ({r['n_exact']}), {r['errors']} errors; ${r['cost_per_box']:.5f} per box.")
    else:
        print(f"Done in {time.time() - t0:.0f}s ({len(run_ts)} boxes).")
    print(client.spend.summary())
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("method", nargs="?", default="", help="report = rebuild the reports without API calls")
    ap.add_argument("--method", dest="method_opt", default="")
    ap.add_argument("--model", default="")
    ap.add_argument("--set", default="dev", choices=["dev", "heldout", "build2"])
    ap.add_argument("--light", default="auto", choices=["auto", "cal"])
    ap.add_argument("--effort", default=EFFORT, choices=["low", "medium", "high", "xhigh", "max"])
    ap.add_argument("--palette", type=int, default=0, choices=[0, 1])
    ap.add_argument("--context", type=int, default=0, choices=[0, 1])
    ap.add_argument("--options", type=int, default=N_OPTIONS)
    ap.add_argument("--shape-filter", type=int, default=0, choices=[0, 1])
    ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--smoke-only", action="store_true")
    a = ap.parse_args()
    a.method = "report" if a.method == "report" else (a.method_opt or a.method)
    try:
        sys.exit(asyncio.run(main(a)))
    except (ConfigError, BudgetExceeded) as e:
        print(f"STOPPED: {e}")
        sys.exit(1)
