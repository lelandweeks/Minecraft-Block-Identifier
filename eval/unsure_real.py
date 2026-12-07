"""Item 5 of PR #5: the unsure flag for the real build, tuned with leave-one-screenshot-out on the 27 development
boxes.

    python -m eval.unsure_real          # palette passes if missing (3-screenshot smoke + projection), then tuning
                                        # -> eval/out/UNSURE_REAL.md, eval/results/unsure_real.json

Configuration: the best one from item 3 (F with Fable), as a single run and as a vote of 3 (item 4).
Signals: vote agreement (votes only), material confidence, shape confidence, the gap between the top two material
confidences, and whether the screenshot's palette (palette pass with the same model, one call per screenshot; NOT
given to the box calls here) contains the answer's material. Always flagged: an error, and a material + shape that
is not a real block.
Rule: flag when any enabled signal fires. Target: catch at least 75% of wrong answers (exact block, strict) with the
fewest flags; ties go to more wrong answers caught, then to the simpler rule.
Leave-one-screenshot-out: for each of the 4 screenshots, tune on the other 3 and apply to it; the held-out folds'
totals are the honest number. The rule the app uses is tuned on all 27 (in-sample).
"""
from __future__ import annotations

import asyncio
import itertools
import json

from app import shapes
from app.client import ModelClient
from app.config import REPO_ROOT
from eval.real_sets import dev_boxes
from eval.report_real import load, voted_store
from eval.run_real import OUT, cond_key, key, palette_key, palettes_for, parse_key

CONFIG = cond_key("F", "claude-fable-5-2")
TARGET = 0.75
CONF = [round(0.05 * i, 2) for i in range(21)] + [1.01]     # 1.01 = flag everything
GAP = [round(0.05 * i, 2) for i in range(11)] + [1.01]
AGREE = (0, 2, 3)   # 0 = off; 2 = flag when no two runs agree; 3 = flag unless all 3 agree
OUT_MD = REPO_ROOT / "eval" / "out" / "UNSURE_REAL.md"
OUT_J = REPO_ROOT / "eval" / "results" / "unsure_real.json"


async def ensure_palettes(payload: dict, ts: list[dict]) -> dict[str, list[str]]:
    c = {**parse_key(CONFIG), "pal": 1}
    have = payload.get("palettes", {}).get(palette_key(c), {})
    shots = sorted({t["fixture"] for t in ts})
    todo = [f for f in shots if f not in have or "error" in have[f]]
    if todo:
        client = ModelClient()
        first = [t for t in ts if t["fixture"] in todo[:3]]
        before = client.spend.read()["total_usd"]
        await palettes_for(client, [next(t for t in first if t["fixture"] == f) for f in todo[:3]], c, payload, ts)
        spent = client.spend.read()["total_usd"] - before
        rest = todo[3:]
        print(f"Palette smoke test: {min(3, len(todo))} screenshots, ${spent:.4f}; projected for the other "
              f"{len(rest)}: ${spent / max(1, min(3, len(todo))) * len(rest):.4f}. {client.spend.summary()}")
        if rest:
            await palettes_for(client, [next(t for t in ts if t["fixture"] == f) for f in rest], c, payload, ts)
        OUT["dev"].write_text(json.dumps(payload, separators=(",", ":")))
    return {f: v["ids"] for f, v in payload["palettes"][palette_key(c)].items()}


def rows(ts: list[dict], store: dict, pals: dict[str, list[str]], voted: bool) -> list[dict]:
    out = []
    for t in ts:
        r = store[key(t)]
        if "error" in r:
            out.append({"fixture": t["fixture"], "wrong": True, "always": True})
            continue
        top = r["materials_top3"]
        c1 = top[0][1] if top and top[0][1] is not None else 0.0
        c2 = top[1][1] if len(top) > 1 and top[1][1] is not None else 0.0
        pal_mats = {shapes.material_of(b) for b in pals.get(t["fixture"], [])}
        out.append({"fixture": t["fixture"], "box": f"{t['fixture'][-11:]} #{t['id']}", "truth": t["truth"],
                    "answer": r["block_id"], "wrong": r["block_id"] != t["truth"],
                    "always": not shapes.compose(r["material"], r["shape"])["exact"],
                    "mat_conf": c1, "shape_conf": r["shape_confidence"], "gap": c1 - c2,
                    "in_palette": r["material"] in pal_mats, "agree": r.get("agreement", 3) if voted else 3})
    return out


def flag(x: dict, p: tuple) -> bool:
    tm, ts_, tg, pal, ag = p
    if x["always"]:
        return True
    return (x["mat_conf"] < tm or x["shape_conf"] < ts_ or x["gap"] < tg or (pal and not x["in_palette"])
            or (ag and x["agree"] < ag))


def metrics(xs: list[dict], p: tuple) -> dict:
    f = [flag(x, p) for x in xs]
    w = [x["wrong"] for x in xs]
    nw = sum(w)
    caught = sum(a and b for a, b in zip(f, w))
    return {"n": len(xs), "n_wrong": nw, "caught": caught, "flagged": sum(f),
            "rate": caught / nw if nw else 1.0}


def complexity(p: tuple) -> int:
    tm, ts_, tg, pal, ag = p
    return sum([tm > 0, ts_ > 0, tg > 0, bool(pal), bool(ag)])


def grid(voted: bool):
    return itertools.product(CONF, CONF, GAP, (False, True), AGREE if voted else (0,))


def tune(xs: list[dict], voted: bool) -> tuple[tuple, dict]:
    best = None
    for p in grid(voted):
        m = metrics(xs, p)
        if m["rate"] < TARGET:
            continue
        k = (m["flagged"], -m["caught"], complexity(p), p)
        if best is None or k < best[0]:
            best = (k, p, m)
    return best[1], best[2]


def describe(p: tuple) -> str:
    tm, ts_, tg, pal, ag = p
    if tm > 1 or ts_ > 1 or tg > 1:
        return "flag everything"
    bits = [f"material confidence < {tm}" if tm else "", f"shape confidence < {ts_}" if ts_ else "",
            f"top-two material gap < {tg}" if tg else "", "answer's material not in the palette" if pal else "",
            {2: "no two runs agree", 3: "not all 3 runs agree"}.get(ag, "")]
    return " or ".join(b for b in bits if b) or "only errors and impossible blocks"


def as_rule(p: tuple) -> dict:
    tm, ts_, tg, pal, ag = p
    return {"kind": "real", "t_material": tm, "t_shape": ts_, "t_gap": tg, "palette": bool(pal), "agree": ag}


def loso(xs: list[dict], voted: bool) -> dict:
    folds = []
    for f in sorted({x["fixture"] for x in xs}):
        train = [x for x in xs if x["fixture"] != f]
        test = [x for x in xs if x["fixture"] == f]
        p, mt = tune(train, voted)
        folds.append({"screenshot": f, "rule": describe(p), "train": mt, "test": metrics(test, p)})
    tot = {k: sum(fd["test"][k] for fd in folds) for k in ("n", "n_wrong", "caught", "flagged")}
    return {"folds": folds, "total": tot}


def curve(xs: list[dict], voted: bool) -> list[dict]:
    """In-sample frontier on all 27: for each number of boxes flagged, the most wrong answers caught."""
    best: dict[int, tuple] = {}
    for p in grid(voted):
        m = metrics(xs, p)
        k = m["flagged"]
        if k not in best or (m["caught"], -complexity(p)) > (best[k][0]["caught"], -complexity(best[k][1])):
            best[k] = (m, p)
    out, top = [], -1
    for k in sorted(best):
        m, p = best[k]
        if m["caught"] > top:
            top = m["caught"]
            out.append({"flagged": k, "caught": m["caught"], "n_wrong": m["n_wrong"], "rule": describe(p)})
    return out


def main() -> None:
    payload = load()
    ts = dev_boxes()
    pals = asyncio.run(ensure_palettes(payload, ts))
    payload = load()
    single = payload["conditions"][CONFIG]
    vs = voted_store(payload, CONFIG, ts)
    sets = {"single run": rows(ts, single, pals, False)}
    if vs:
        sets["vote of 3"] = rows(ts, vs[0], pals, True)
    res = {"config": CONFIG, "target": TARGET, "palette_ids": pals}
    L = ["# Unsure flag on the real build (PR #5, item 5)", "",
         "Generated by `python -m eval.unsure_real` (no API calls once the palette passes are cached). Configuration: "
         "F with Claude Fable (the best of item 3), as a single run and as a vote of 3. **27 development boxes: a small "
         "sample.**", "",
         "Signals: material confidence (call 2's top material), shape confidence (call 1), the gap between the top two "
         "material confidences, whether the screenshot's palette contains the answer's material (a Fable palette pass "
         "per screenshot, used only as this signal), and, for the vote, how many of the 3 runs gave the final block. "
         "Always flagged: errors and a material + shape that is not a real block. A box is flagged when any enabled "
         "signal fires.", "",
         f"Target: catch at least {TARGET:.0%} of wrong answers (exact block, strict) with the fewest flags. "
         "**Leave-one-screenshot-out:** tune on 3 screenshots, apply to the 4th, four times; the totals over the "
         "held-out screenshots are the honest numbers. \"Flag everything\" catches every wrong answer by flagging "
         "all 27 boxes.", ""]
    for name, xs in sets.items():
        voted = name != "single run"
        lo = loso(xs, voted)
        p_all, m_all = tune(xs, voted)
        cv = curve(xs, voted)
        tot = lo["total"]
        beats = tot["caught"] / max(1, tot["n_wrong"]) >= TARGET and tot["flagged"] < tot["n"]
        res[name] = {"loso": lo, "rule_all": as_rule(p_all), "rule_all_text": describe(p_all), "in_sample": m_all,
                     "curve": cv, "beats_flag_everything": beats}
        L += [f"## {name}", "", f"Wrong answers: {m_all['n_wrong']} of {m_all['n']}.", "",
              "### Leave-one-screenshot-out", "",
              "| Held-out screenshot | Rule tuned on the other 3 | Wrong | Caught | Flagged |", "|---|---|---|---|---|"]
        for fd in lo["folds"]:
            L.append(f"| {fd['screenshot'][-11:]} | {fd['rule']} | {fd['test']['n_wrong']} | {fd['test']['caught']} | "
                     f"{fd['test']['flagged']} of {fd['test']['n']} |")
        L += [f"| **total** | | {tot['n_wrong']} | **{tot['caught']}** ({100 * tot['caught'] / max(1, tot['n_wrong']):.0f}%) "
              f"| **{tot['flagged']} of {tot['n']}** |", "",
              ("**This beats flagging everything on the held-out screenshots**: it meets the 75% target with fewer flags."
               if beats else "**Nothing beats \"flag everything\" on the held-out screenshots**: the tuned rules either "
               "miss the 75% target there or flag every box."), "",
              f"Rule tuned on all 27 (used by the app): **{describe(p_all)}**. In-sample (optimistic): catches "
              f"{m_all['caught']} of {m_all['n_wrong']} wrong answers, flags {m_all['flagged']} of {m_all['n']}.", "",
              "### Curve (in-sample, all 27)", "", "For each number of boxes flagged, the most wrong answers any rule "
              "in the grid catches.", "", "| Boxes flagged | Wrong caught | A rule that does it |", "|---|---|---|"]
        for c in cv:
            L.append(f"| {c['flagged']} | {c['caught']} of {c['n_wrong']} | {c['rule']} |")
        L.append("")
    L += ["## Signals per box (single run)", "",
          "| Box | True block | Answer | Material conf. | Shape conf. | Gap | Material in palette |" + (
              " Agreement (vote) |" if "vote of 3" in sets else ""),
          "|---|---|---|---|---|---|---|" + ("---|" if "vote of 3" in sets else "")]
    for i, x in enumerate(sets["single run"]):
        if "box" not in x:
            continue
        ag = f" {sets['vote of 3'][i]['agree']} of 3 |" if "vote of 3" in sets else ""
        L.append(f"| {x['box']} | {x['truth']} | {'✓' if not x['wrong'] else '✗ ' + x['answer']} | {x['mat_conf']:.2f} | "
                 f"{x['shape_conf']:.2f} | {x['gap']:.2f} | {'yes' if x['in_palette'] else 'no'} |{ag}")
    L.append("")
    OUT_MD.parent.mkdir(exist_ok=True)
    OUT_MD.write_text("\n".join(L))
    OUT_J.write_text(json.dumps(res, indent=1))
    for name in sets:
        r = res[name]
        print(name, "| LOSO", r["loso"]["total"], "| beats flag-everything:", r["beats_flag_everything"],
              "| all-27 rule:", r["rule_all_text"], r["in_sample"])


if __name__ == "__main__":
    main()
