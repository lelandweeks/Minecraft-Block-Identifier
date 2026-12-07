"""Similarity gate for the examples (PR #12, item 3): show a confirmed crop only when it is close to the new box by
the colour distance already used to pick examples (app/memory.py COLOUR FEATURE, GATE_DISTANCE).

Fixed before any gated run:
- Tuning on Crimson Hearth only (58 boxes, used in PRs #5-#11): k = 10, ordering seed 1, the frozen memory (6
  examples, wording A): the same runs as eval/out/LEARNING.md, whose gate-off answers are cached.
- Candidates: the 25th and 50th percentiles of the colour distance of the examples shown in those runs without a
  gate (15.8 and 23.2). The 75th percentile (31.4) was left out to save budget: it would drop few examples.
- Choice: the most exact answers of the 48 boxes; tie -> more exact on boxes whose block type was not yet confirmed;
  tie -> the larger cut-off.
- Test: one run on the cherry blossom house (41 boxes, used in PRs #9-#11) at k = 10, ordering seed 1, gate on, against
  the stored gate-off run on the same 31 boxes (eval/results/results_learning.json), split by "block type already
  confirmed" and "not yet confirmed". Keep the gate only if the not-yet-confirmed group does not get worse and the
  confirmed group drops by at most 1 box.

A gated request whose examples and options are the same as without the gate, or that has no example left (= memory
off), is byte-identical to a cached one and costs nothing; only the others are new calls.

    python -m eval.run_gate tune [--smoke-only]
    python -m eval.run_gate cherry [--smoke-only]
    python -m eval.run_gate report          # eval/out/GATE.md, no API calls
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys

import numpy as np

from app import memory as pmemory
from app.client import BudgetExceeded, ModelClient, ModelError
from app.config import REPO_ROOT, ConfigError
from app.pipeline import identify_box
from eval.real_sets import build2_boxes, crimson_boxes
from eval.run_learning import EFFORT, METHOD, MODEL, confirmed, ordering, scores
from eval.run_real import correction, image, key
from eval.common import compact, ledger_usd, room_usd

OUT = REPO_ROOT / "eval" / "results" / "results_gate.json"
REPORT = REPO_ROOT / "eval" / "out" / "GATE.md"
LEARNING = REPO_ROOT / "eval" / "results" / "results_learning.json"
K, SEED, SMOKE = 10, 1, 3
PERCENTILES = (25, 50)


def target(t: dict, ts: list[dict]) -> np.ndarray:
    img = correction(t, "auto", ts).apply(image(t)).convert("RGB")
    return pmemory.colour_feature(img.crop(tuple(int(round(v)) for v in t["box"])))


def setup(ts: list[dict]) -> tuple[list[dict], list[dict], dict]:
    """(memory boxes, scored boxes, target features) for k = K, ordering SEED."""
    o = ordering(ts, SEED)
    return o[:K], o[K:], {key(t): target(t, ts) for t in o[K:]}


def candidates() -> list[float]:
    ts = crimson_boxes()
    mem_ts, rest, tg = setup(ts)
    mem = [confirmed(m, ts) for m in mem_ts]
    d = [pmemory.distance(c, tg[key(t)]) for t in rest for c in pmemory.choose_examples(mem, tg[key(t)])]
    return [round(float(x), 1) for x in np.percentile(d, PERCENTILES)]


def is_new(mem: list, tg: np.ndarray, cut: float) -> bool:
    """Whether the gated request differs from both cached ones (gate off, and memory off)."""
    g = pmemory.gated(mem, tg, cut)
    ex0, ex1 = pmemory.choose_examples(mem, tg), pmemory.choose_examples(g, tg)
    if not ex1:
        return False
    return not (all(a is b for a, b in zip(ex0, ex1)) and len(ex0) == len(ex1)
                and pmemory.option_materials(mem, tg) == pmemory.option_materials(g, tg))


async def run(client: ModelClient, ts: list[dict], cut: float, store: dict, smoke_only: bool) -> int:
    mem_ts, rest, tg = setup(ts)
    mem = [confirmed(m, ts) for m in mem_ts]
    todo = [t for t in rest if key(t) not in store]
    new = [t for t in todo if is_new(mem, tg[key(t)], cut)]
    print(f"cut-off {cut}: {len(rest)} boxes, {len(todo)} to run, {len(new)} of them new requests "
          f"(the rest are byte-identical to cached ones). {client.spend.summary()}")

    async def one(t):
        try:
            res, cost = await identify_box(client, image(t), t["box"], METHOD, EFFORT, correction=correction(t, "auto", ts),
                                           model=MODEL, memory=mem, memory_gate=cut)
        except ModelError as e:
            store[key(t)] = {"error": str(e), "cost": 0.0, "cost_at_call": 0.0}
            return
        store[key(t)] = {**compact(res, cost), "memory": res["memory"]}

    smoke = new[:SMOKE]
    before = ledger_usd(client)
    for t in smoke:
        await one(t)
    spent = ledger_usd(client) - before
    left_new = [t for t in new if key(t) not in store]
    per = spent / max(1, len(smoke))
    projected = per * len(left_new)
    print(f"Smoke test: {len(smoke)} new runs, ${spent:.4f} (${per:.4f} each). Projected for the other "
          f"{len(left_new)} new runs: ${projected:.4f}. {client.spend.summary()}")
    if smoke_only:
        return 0
    if projected > room_usd(client) * 0.9:
        print("STOP: the projection does not fit under the eval ledger's cap (SPEND_CEILING_USD) with a 10% margin.")
        return 2
    rest_todo = [t for t in todo if key(t) not in store]
    await asyncio.gather(*(one(t) for t in rest_todo))
    print(f"Done. {client.spend.summary()}")
    return 0


def gate_off(set_name: str) -> dict:
    """The stored gate-off memory run at k = K, ordering SEED (eval/results/results_learning.json)."""
    d = json.loads(LEARNING.read_text())
    return d[set_name]["runs"]["n=6|w=A"][f"seed={SEED}"][f"k={K}"]


def split(ts: list[dict], recs: dict) -> dict:
    mem_ts, rest, _ = setup(ts)
    seen_ids = {t["truth"] for t in mem_ts}
    out = {}
    for name, sub in (("all", rest), ("seen", [t for t in rest if t["truth"] in seen_ids]),
                      ("unseen", [t for t in rest if t["truth"] not in seen_ids])):
        out[name] = scores([(t, recs[key(t)]) for t in sub]) if all(key(t) in recs for t in sub) else None
    return out


def decision(on: dict, off: dict) -> tuple[bool, str]:
    du = on["unseen"]["exact"] - off["unseen"]["exact"]
    ds = on["seen"]["exact"] - off["seen"]["exact"]
    keep = du >= 0 and ds >= -1
    why = (f"not yet confirmed {off['unseen']['exact']} -> {on['unseen']['exact']} of {on['unseen']['n']} ({du:+d}); "
           f"already confirmed {off['seen']['exact']} -> {on['seen']['exact']} of {on['seen']['n']} ({ds:+d})")
    return keep, why


def choose(payload: dict) -> float | None:
    ts = crimson_boxes()
    best = None
    for cut in payload.get("tune", {}).get("candidates", []):
        recs = payload["tune"]["runs"].get(str(cut), {})
        sp = split(ts, recs)
        if sp["all"] is None:
            return None
        rank = (-sp["all"]["exact"], -sp["unseen"]["exact"], -cut)
        if best is None or rank < best[0]:
            best = (rank, cut)
    return best[1] if best else None


def pct(a, n):
    return f"{a}/{n} ({100 * a / n:.1f}%)" if n else "–"


def row(label: str, sp: dict, cost: float | None = None) -> str:
    a, s, u = sp["all"], sp["seen"], sp["unseen"]
    return (f"| {label} | **{pct(a['exact'], a['n'])}** | {pct(a['material'], a['n'])} | {pct(a['shape'], a['n'])} | "
            f"{pct(s['exact'], s['n'])} | {pct(u['exact'], u['n'])} |" + (f" ${cost:.2f} |" if cost is not None else " – |"))


def shown(recs: dict) -> str:
    ex = [len((r.get("memory") or {}).get("examples", [])) for r in recs.values() if "error" not in r]
    none = sum(1 for n in ex if n == 0)
    return f"{sum(ex) / max(1, len(ex)):.1f} examples per box on average; {none} of {len(ex)} boxes had none left"


HEAD = ["| Memory | Exact | Material | Shape | Exact, block type already confirmed | Exact, not yet confirmed | New spend |",
        "|---|---|---|---|---|---|---|"]


def write_report(payload: dict) -> None:
    L = ["# Similarity gate for the examples (PR #12)", "",
         "Generated by `python -m eval.run_gate report` from eval/results/results_gate.json and eval/results/results_learning.json. "
         "F with Claude Fable, effort medium, one run per box; memory = 6 examples, wording A; k = 10 confirmed "
         "blocks (the first 10 boxes of ordering seed 1), the other boxes scored. A confirmed crop is shown only when "
         "its colour distance to the new box (app/memory.py COLOUR FEATURE: mean Lab and the spread of L over the "
         "block's pixels) is at most the cut-off. Both builds were used before this PR (Crimson Hearth in PRs #5-#11, "
         "the cherry blossom house in PRs #9-#11), so neither is a fresh test.", "",
         "Rules, fixed before any gated run: candidates = the 25th and 50th percentiles of the distances of the "
         "examples shown on Crimson Hearth without a gate; choose the most exact on Crimson Hearth (tie: more exact "
         "on not-yet-confirmed blocks, then the larger cut-off); then one run on the cherry blossom house; keep the "
         "gate only if the not-yet-confirmed group does not get worse and the already-confirmed group drops by at "
         "most 1 box.", ""]
    tune = payload.get("tune")
    if tune:
        ts = crimson_boxes()
        L += ["## Choosing the cut-off: Crimson Hearth, 48 boxes", ""] + HEAD
        L.append(row("no gate (stored, eval/out/LEARNING.md)", split(ts, gate_off("dev"))))
        for cut in tune["candidates"]:
            recs = tune["runs"].get(str(cut), {})
            sp = split(ts, recs)
            if sp["all"]:
                L.append(row(f"gate {cut}", sp, tune.get("new_usd", {}).get(str(cut))))
        L.append("")
        for cut in tune["candidates"]:
            if tune["runs"].get(str(cut)):
                L.append(f"- gate {cut}: {shown(tune['runs'][str(cut)])}.")
        c = choose(payload)
        L += ["", f"Chosen: **{c}**." if c is not None else "Not chosen yet (runs missing).", ""]
    ch = payload.get("cherry")
    if ch and ch.get("runs"):
        ts = build2_boxes()
        on, off = split(ts, ch["runs"]), split(ts, gate_off("heldout"))
        if on["all"]:
            keep, why = decision(on, off)
            L += [f"## Test: cherry blossom house, 31 boxes, gate {ch['gate']}", ""] + HEAD
            L += [row("no gate (stored, eval/out/LEARNING.md)", off), row(f"gate {ch['gate']}", on, ch.get("new_usd")), "",
                  f"- gate {ch['gate']}: {shown(ch['runs'])}.", "",
                  f"Decision: **{'keep the gate' if keep else 'no gate'}**: {why}.", "",
                  "One run per box on 31 boxes: a difference of a box or two is within what a second run of the same "
                  "boxes could change, so this says the gate did not hurt here, not that it helps by this much.", ""]
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text("\n".join(L) + "\n")
    print(f"Wrote {REPORT.relative_to(REPO_ROOT)}")


async def main(a) -> int:
    payload = json.loads(OUT.read_text()) if OUT.is_file() else {}
    if a.cmd == "report":
        write_report(payload)
        return 0
    client = ModelClient()
    if a.cmd == "tune":
        tune = payload.setdefault("tune", {})
        tune["candidates"] = tune.get("candidates") or candidates()
        ts = crimson_boxes()
        for cut in tune["candidates"]:
            before = ledger_usd(client)
            rc = await run(client, ts, cut, tune.setdefault("runs", {}).setdefault(str(cut), {}), a.smoke_only)
            tune.setdefault("new_usd", {})[str(cut)] = round(tune.get("new_usd", {}).get(str(cut), 0) + ledger_usd(client) - before, 4)
            OUT.write_text(json.dumps(payload, separators=(",", ":")))
            if rc:
                return rc
    else:
        cut = choose(payload)
        if cut is None:
            print("Run `tune` first.")
            return 1
        ch = payload.setdefault("cherry", {"gate": cut, "runs": {}})
        before = ledger_usd(client)
        rc = await run(client, build2_boxes(), cut, ch["runs"], a.smoke_only)
        ch["new_usd"] = round(ch.get("new_usd", 0) + ledger_usd(client) - before, 4)
        OUT.write_text(json.dumps(payload, separators=(",", ":")))
        if rc:
            return rc
    if not a.smoke_only:
        write_report(payload)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["tune", "cherry", "report"])
    ap.add_argument("--smoke-only", action="store_true")
    a = ap.parse_args()
    try:
        sys.exit(asyncio.run(main(a)))
    except (ConfigError, BudgetExceeded) as e:
        print(f"STOPPED: {e}")
        sys.exit(1)
