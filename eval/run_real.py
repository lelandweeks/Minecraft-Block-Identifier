"""Real-build scored test: every box saved on the /score page (samples/fixture_real_*.json, git-ignored), scored
with one method + model per run, exactly as the app runs it: auto-exposure for the whole screenshot, no calibration.

    python -m eval.run_real                                   # the app default (APP_METHOD / APP_MODEL)
    python -m eval.run_real --method F --model claude-opus-5-5
    python -m eval.run_real --method H --light cal            # + one calibration click per screenshot
    python -m eval.run_real --smoke-only ...                  # only the smoke test and the projection
    python -m eval.run_real report                            # no API calls: rewrite eval/REAL.md

Every run first scores SMOKE boxes, prints the new spend and the projected cost of the rest, and stops if the
projection does not fit the room left under the total and the model's ceiling (10% margin).

--light cal: per screenshot, one labelled cobblestone box (a full cube first, else any cobblestone shape), else an
andesite one, is the calibration click (app/light.py) and is left out of scoring. A screenshot without such a box is
left out of the calibration comparison. The comparison is on the same boxes with and without the click.

Reports (eval/REAL.md, eval/results_real.json: numbers and block IDs only): material, top-3 material, shape and exact
block, the unsure flag (wrong answers flagged / boxes flagged), cost per box, a per-box table, the calibration
comparison and the app-default rule (best exact block; within 1 box the cheaper wins).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time

from PIL import Image

from app import light, realfix
from app.client import PRICES, BudgetExceeded, ModelClient, ModelError
from app.config import REPO_ROOT, ConfigError, settings
from app.pipeline import MODELS, identify_box, unsure_rule
from eval.equivalences import same_look, same_visible_texture
from eval.run import pct
from eval.run_fg import EFFORT, same_shape
from eval.run_v4 import compact

OUT_JSON = REPO_ROOT / "eval" / "results_real.json"
OUT_MD = REPO_ROOT / "eval" / "REAL.md"
SMOKE = 5
CAL_MATERIALS = ("cobblestone", "andesite")
SHORT = {"claude-haiku-5-5": "Haiku", "claude-sonnet-5-5": "Sonnet", "claude-opus-5-5": "Opus"}


def cond_key(method: str, model: str, light_mode: str = "auto") -> str:
    return f"{method}|{model}|light={light_mode}"


def parse_key(k: str) -> dict:
    method, model, lt = k.split("|")
    return {"method": method, "model": model, "light": lt.split("=")[1]}


def label(k: str) -> str:
    c = parse_key(k)
    return f"{c['method']} ({SHORT.get(c['model'], c['model'])})"


def boxes() -> list[dict]:
    out = []
    for fx in realfix.load_all():
        for b in fx["boxes"]:
            out.append({"fixture": fx["name"], "screenshot": str(REPO_ROOT / fx["screenshot"]), "id": b["id"],
                        "box": b["box"], "truth": b["block_id"], "material": b["material"], "shape": b["shape"]})
    return out


def key(t: dict) -> str:
    return f"{t['fixture']}|{t['id']}|{','.join(map(str, t['box']))}|{t['truth']}"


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


async def run(client: ModelClient, ts: list[dict], cond: str, store: dict, all_ts: list[dict]) -> None:
    c = parse_key(cond)

    async def one(t):
        k = key(t)
        if k in store:
            return
        try:
            res, cost = await identify_box(client, image(t), t["box"], c["method"], EFFORT,
                                           correction=correction(t, c["light"], all_ts), model=c["model"])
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


def score(ts: list[dict], store: dict) -> dict:
    rs = [(t, store.get(key(t), {"error": "not run"})) for t in ts]
    n = len(rs)
    ok = [(t, r) for t, r in rs if "error" not in r]
    wrong = [(t, r) for t, r in rs if not right(t, r)]
    flagged = [(t, r) for t, r in rs if "error" in r or r.get("unsure")]
    caught = [x for x in wrong if "error" in x[1] or x[1].get("unsure")]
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
            "cost_usd": sum(r.get("cost_at_call", 0.0) for _, r in rs),
            "cost_per_box": sum(r.get("cost_at_call", 0.0) for _, r in rs) / n}


def default_rule(summ: dict) -> dict | None:
    """Best exact block on all the boxes; within 1 box of the best, the cheaper (cost per box) wins."""
    rows = {k: v for k, v in summ.items() if parse_key(k)["light"] == "auto"}
    if not rows:
        return None
    best = max(v["n_exact"] for v in rows.values())
    close = [k for k, v in rows.items() if best - v["n_exact"] <= 1]
    winner = min(close, key=lambda k: (rows[k]["cost_per_box"], -rows[k]["n_exact"]))
    top = min((k for k, v in rows.items() if v["n_exact"] == best), key=lambda k: rows[k]["cost_per_box"])
    return {"best_exact": best, "within_1_box": close, "winner": winner, "best_method": top}


def write(payload: dict) -> dict:
    ts = boxes()
    conds = payload["conditions"]
    full = {k: score(ts, s) for k, s in conds.items() if parse_key(k)["light"] == "auto" and all(key(t) in s for t in ts)}
    order = sorted(full, key=lambda k: (-full[k]["n_exact"], full[k]["cost_per_box"]))
    shots = sorted({t["fixture"] for t in ts})
    sname = {f: f"S{i + 1}" for i, f in enumerate(shots)}
    n = len(ts)
    rule = default_rule(full)
    L = ["# Real-build scored test (small sample)", "",
         f"**{n} boxes on {len(shots)} screenshots of one build (Crimson Hearth), labelled by hand on the `/score` page. "
         f"This is a small sample: one box is {100 / n:.1f} points, and the differences between methods below are a "
         "few boxes.** The screenshots are not in this repository.", "",
         f"Generated by `python -m eval.run_real` (`python -m eval.run_real report` rebuilds it without API calls). "
         f"Every method: mask, auto-exposure for the whole screenshot, no calibration, shape examples, no rotations, "
         f"effort `{EFFORT}`. F = the model decides the material (call 2 picks among the lookup's top 10 + its own 3 "
         "guesses); H = the lookup decides the material, the model only gives the shape; H3 = the lookup decides full "
         "cubes that fill the box, F otherwise.", "",
         "Screenshots: " + ", ".join(f"{sname[f]} = {f} ({sum(t['fixture'] == f for t in ts)} boxes)" for f in shots)
         + ".", "",
         "## Methods", "",
         "Exact = strict block ID. Look-identical and same visible texture as in `eval/RESULTS_V4.md`. Unsure: wrong "
         "answers flagged / all boxes flagged. Cost per box = what the calls cost when they were made.", "",
         "| Method | Material | Material top 3 | Shape | Exact | Exact (look-identical) | Exact (same visible texture) "
         "| Wrong flagged | Boxes flagged | Material calls | Cost per box |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for k in order:
        r = full[k]
        L.append(f"| {label(k)} | {pct(r['material'])} | {pct(r['material_top3'])} | {pct(r['shape'])} | "
                 f"**{pct(r['exact'])}** ({r['n_exact']}) | {pct(r['exact_li'])} | {pct(r['exact_tex'])} | "
                 f"{r['n_caught']} of {r['n_wrong']} | {r['n_flagged']} of {r['n']} | {r['material_calls']} | "
                 f"${r['cost_per_box']:.5f} |")
    L += ["", "Unsure rules: H, H3 and F (Haiku) use their own rules (tuned on fixture 01); F (Sonnet) uses PR #3's G "
          "rule (F with Sonnet, tuned on fixture 01); F (Opus) uses F's Haiku rule, **not tuned for Opus**.", ""]
    if rule:
        L += ["## App default", "",
              "Rule (set by the user for this test): best exact block on these boxes; within 1 box, the cheaper wins.", "",
              f"Best: {rule['best_exact']} of {n}. Within 1 box: {', '.join(label(k) for k in rule['within_1_box'])}. "
              f"**Default: {label(rule['winner'])}.** This picks the default on the same {n} boxes it is scored on, so "
              "its number here is an optimistic estimate.", ""]
    L += ["## Exact block per screenshot", "", "| Screenshot | Boxes | " + " | ".join(label(k) for k in order) + " |",
          "|---|---|" + "---|" * len(order)]
    for f in shots:
        sub = [t for t in ts if t["fixture"] == f]
        L.append(f"| {sname[f]} | {len(sub)} | " + " | ".join(
            f"{score(sub, conds[k])['n_exact']}" for k in order) + " |")
    L += ["", "## Per box", "", "✓ = exact block; otherwise the answer given.", "",
          "| Box | True block | " + " | ".join(label(k) for k in order) + " |", "|---|---|" + "---|" * len(order)]
    for t in ts:
        cells = []
        for k in order:
            r = conds[k][key(t)]
            cells.append("error" if "error" in r else ("✓" if right(t, r) else f"✗ {r['block_id']}"))
        L.append(f"| {sname[t['fixture']]} #{t['id']} | {t['truth']} | " + " | ".join(cells) + " |")
    L.append("")
    res = {"n": n, "screenshots": {sname[f]: f for f in shots}, "summary": full, "default_rule": rule}
    # ---- calibration ----
    cal = {k: s for k, s in conds.items() if parse_key(k)["light"] == "cal"}
    sub = cal_scored(ts)
    cb = cal_boxes(ts)
    for kc, sc in cal.items():
        c = parse_key(kc)
        ka = cond_key(c["method"], c["model"], "auto")
        if ka not in conds or not all(key(t) in sc for t in sub):
            continue
        a, b = score(sub, conds[ka]), score(sub, sc)
        res.setdefault("calibration", {})[kc] = {"auto": a, "cal": b}
        L += [f"## Calibration: {label(kc)}", "",
              f"One calibration click per screenshot on a labelled cobblestone (else andesite) box, left out of scoring; "
              f"{len(sub)} boxes on {len(cb)} screenshots. "
              + ", ".join(f"{sname[f]}: #{t['id']} {t['truth']}" for f, t in cb.items())
              + (f". Not in this comparison (no cobblestone or andesite box): "
                 + ", ".join(sname[f] for f in shots if f not in cb) if len(cb) < len(shots) else "") + ".", "",
              "| Correction | Material | Material top 3 | Shape | Exact | Wrong flagged | Boxes flagged |",
              "|---|---|---|---|---|---|---|"]
        for name, r in (("auto-exposure", a), ("auto-exposure + calibration", b)):
            L.append(f"| {name} | {pct(r['material'])} | {pct(r['material_top3'])} | {pct(r['shape'])} | "
                     f"{pct(r['exact'])} ({r['n_exact']}) | {r['n_caught']} of {r['n_wrong']} | {r['n_flagged']} of {r['n']} |")
        factors = []
        for f, t in cb.items():
            corr = correction(t, "cal", ts)
            factors.append(f"{sname[f]} gain ×{corr.gain:.2f}, factors R {corr.factors[0]:.2f} G {corr.factors[1]:.2f} "
                           f"B {corr.factors[2]:.2f}")
        L += ["", "Corrections: " + "; ".join(factors) + ".", "", "| Box | True block | Auto-exposure | + calibration |",
              "|---|---|---|---|"]
        for t in sub:
            ra, rb = conds[ka][key(t)], sc[key(t)]
            cell = lambda r: "error" if "error" in r else ("✓" if right(t, r) else f"✗ {r['block_id']}")  # noqa: E731
            if cell(ra) != cell(rb):
                L.append(f"| {sname[t['fixture']]} #{t['id']} | {t['truth']} | {cell(ra)} | {cell(rb)} |")
        L += ["", "(Only boxes whose answer changed are listed.)", ""]
    OUT_MD.write_text("\n".join(L))
    payload["summary"] = res
    OUT_JSON.write_text(json.dumps(payload, separators=(",", ":")))
    print(f"Wrote {OUT_MD.relative_to(REPO_ROOT)}")
    return res


# ---------- main ----------

async def main(a) -> int:
    payload = json.loads(OUT_JSON.read_text()) if OUT_JSON.is_file() else {}
    payload.setdefault("conditions", {})
    if a.method == "report":
        write(payload)
        return 0
    ts = boxes()
    if not ts:
        print("No real-build fixtures in samples/ yet. Label some on http://127.0.0.1:8000/score first.")
        return 1
    method = (a.method or settings.app_method).upper()
    model = a.model or settings.app_model or MODELS.get(method, "")
    if method not in MODELS or model not in PRICES:
        print(f"Method must be one of {', '.join(MODELS)} and the model one of {', '.join(PRICES)}.")
        return 1
    cond = cond_key(method, model, a.light)
    run_ts = cal_scored(ts) if a.light == "cal" else ts
    client = ModelClient()
    store = payload["conditions"].setdefault(cond, {})
    rule = unsure_rule(method, model)
    print(f"{cond}: {len(run_ts)} boxes on {len({t['fixture'] for t in run_ts})} screenshot(s), effort {EFFORT}, "
          f"unsure rule {rule}.\n{client.spend.summary()}")
    smoke = run_ts[::max(1, len(run_ts) // SMOKE)][:SMOKE]
    before = client.spend.read()
    await run(client, smoke, cond, store, ts)
    OUT_JSON.write_text(json.dumps(payload, separators=(",", ":")))
    after = client.spend.read()
    spent = after["total_usd"] - before["total_usd"]
    per_box = spent / len(smoke)
    todo = [t for t in run_ts if key(t) not in store]
    projected = per_box * len(todo)
    m_room = client.spend.model_ceilings.get(model, float("inf")) - after["by_model"].get(model, {}).get("usd", 0.0)
    room = min(client.spend.ceiling - after["total_usd"], m_room)
    errs = sum("error" in store[key(t)] for t in smoke)
    print(f"Smoke test: {len(smoke)} boxes, ${spent:.4f} new spend (${per_box:.5f} per box), {errs} errors. "
          f"Projected for the other {len(todo)} boxes: ${projected:.4f}. Room left (total and {model}): ${room:.4f}.")
    for t in smoke:
        r = store[key(t)]
        print(f"  {t['truth']}: -> {r.get('block_id')} {r.get('error', '')}")
    if a.smoke_only:
        return 0
    if projected > room * 0.9:
        print("STOP: the projected cost does not fit the remaining budget with a 10% margin.")
        return 2
    t0 = time.time()
    await run(client, run_ts, cond, store, ts)
    OUT_JSON.write_text(json.dumps(payload, separators=(",", ":")))
    r = score(run_ts, store)
    print(f"Done in {time.time() - t0:.0f}s. {r['n']} boxes: material {pct(r['material'])}, shape {pct(r['shape'])}, "
          f"exact {pct(r['exact'])} ({r['n_exact']}); wrong flagged {r['n_caught']} of {r['n_wrong']}, boxes flagged "
          f"{r['n_flagged']}; ${r['cost_per_box']:.5f} per box. {client.spend.summary()}")
    write(payload)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("method", nargs="?", default="", help="report = rebuild eval/REAL.md without API calls")
    ap.add_argument("--method", dest="method_opt", default="")
    ap.add_argument("--model", default="")
    ap.add_argument("--light", default="auto", choices=["auto", "cal"])
    ap.add_argument("--smoke-only", action="store_true")
    a = ap.parse_args()
    a.method = "report" if a.method == "report" else (a.method_opt or a.method)
    try:
        sys.exit(asyncio.run(main(a)))
    except (ConfigError, BudgetExceeded) as e:
        print(f"STOPPED: {e}")
        sys.exit(1)
