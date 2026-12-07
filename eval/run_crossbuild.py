"""Cross-build eval (PR #12, item 5): does the corrections library help on another build?

The builder's existing labels are the library: all 58 Crimson Hearth boxes for the 41 cherry blossom house boxes, and
the reverse. Each box is identified once with memory from the library only (no confirmed block of its own build),
worded "confirmed in another build", under the similarity gate (app/memory.py GATE_DISTANCE) and the frozen memory
(6 examples, wording A), F with Claude Fable, effort medium. A library crop = the labelled box cut from its screenshot
with that screenshot's auto-exposure (the same cut as the learning curve and the app's library).
Compared with the stored no-memory run on the same boxes (eval/results/results_learning.json, k = 0), split by whether the
box's block type is in the library. A box with no library crop close enough in colour gets the plain request, which
is the cached no-memory one. Both builds were used before (PRs #5-#11), and they are two builds by one builder with
similar lighting: this is not a test of builds by other people or in other light.

    python -m eval.run_crossbuild [--smoke-only]
    python -m eval.run_crossbuild report       # eval/out/CROSSBUILD.md, no API calls
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys

from app import memory as pmemory
from app.client import BudgetExceeded, ModelClient, ModelError
from app.config import REPO_ROOT, ConfigError
from app.pipeline import identify_box
from eval.real_sets import build2_boxes, crimson_boxes
from eval.run_gate import target
from eval.run_learning import EFFORT, METHOD, MODEL, confirmed, scores
from eval.run_real import correction, image, key
from eval.common import compact, ledger_usd, room_usd

OUT = REPO_ROOT / "eval" / "results" / "results_crossbuild.json"
REPORT = REPO_ROOT / "eval" / "out" / "CROSSBUILD.md"
LEARNING = REPO_ROOT / "eval" / "results" / "results_learning.json"
SMOKE = 3
# (target build, its boxes, stored no-memory set in results_learning.json, library build, its boxes)
PAIRS = (("cherry", build2_boxes, "heldout", "crimson", crimson_boxes),
         ("crimson", crimson_boxes, "dev", "cherry", build2_boxes))
NAMES = {"cherry": "cherry blossom house", "crimson": "Crimson Hearth"}


def library(lib_ts: list[dict], lib_name: str) -> list[pmemory.Confirmed]:
    return [pmemory.Confirmed(t["truth"], confirmed(t, lib_ts).crop, f"library:{lib_name}", other_build=True)
            for t in lib_ts]


async def main(a) -> int:
    payload = json.loads(OUT.read_text()) if OUT.is_file() else {}
    if a.cmd == "report":
        write_report(payload)
        return 0
    client = ModelClient()
    print(client.spend.summary())
    plan = []
    for tgt, tf, _, lib_name, lf in PAIRS:
        ts, lib = tf(), library(lf(), lib_name)
        store = payload.setdefault(tgt, {"library": lib_name, "gate": pmemory.GATE_DISTANCE, "runs": {}})
        for t in ts:
            if key(t) in store["runs"]:
                continue
            new = bool(pmemory.choose_examples(pmemory.gated(lib, target(t, ts), pmemory.GATE_DISTANCE), target(t, ts)))
            plan.append((tgt, t, ts, lib, new))
    n_new = sum(p[4] for p in plan)
    print(f"{len(plan)} box runs to do, {n_new} of them new requests (the others have no library crop close enough: "
          "the cached no-memory request).")

    async def one(p):
        tgt, t, ts, lib, _ = p
        try:
            res, cost = await identify_box(client, image(t), t["box"], METHOD, EFFORT, correction=correction(t, "auto", ts),
                                           model=MODEL, memory=lib)
        except ModelError as e:
            payload[tgt]["runs"][key(t)] = {"error": str(e), "cost": 0.0, "cost_at_call": 0.0}
            return
        payload[tgt]["runs"][key(t)] = {**compact(res, cost), "memory": res["memory"]}

    smoke = [p for p in plan if p[4]][:SMOKE]
    before = ledger_usd(client)
    for p in smoke:
        await one(p)
    OUT.write_text(json.dumps(payload, separators=(",", ":")))
    spent = ledger_usd(client) - before
    per = spent / max(1, len(smoke))
    projected = per * (n_new - len(smoke))
    print(f"Smoke test: {len(smoke)} new runs, ${spent:.4f} (${per:.4f} each). Projected for the other "
          f"{n_new - len(smoke)} new runs: ${projected:.4f}. {client.spend.summary()}")
    if a.smoke_only:
        return 0
    if projected > room_usd(client) * 0.9:
        print("STOP: the projection does not fit under the eval ledger's cap (SPEND_CEILING_USD) with a 10% margin.")
        return 2
    await asyncio.gather(*(one(p) for p in plan if key(p[1]) not in payload[p[0]]["runs"]))
    OUT.write_text(json.dumps(payload, separators=(",", ":")))
    print(f"Done. {client.spend.summary()}")
    write_report(payload)
    return 0


def pct(a, n):
    return f"{a}/{n} ({100 * a / n:.1f}%)" if n else "–"


def table(payload: dict) -> tuple[list[str], dict]:
    stored = json.loads(LEARNING.read_text())
    out = ["| Boxes | Library | Group | Boxes | Exact, no memory | Exact, library | Material, no memory | "
           "Material, library | Shape, no memory | Shape, library |", "|---|---|---|---|---|---|---|---|---|---|"]
    summary = {}
    for tgt, tf, set_name, lib_name, lf in PAIRS:
        st = payload.get(tgt)
        ts = tf()
        if not st or any(key(t) not in st["runs"] for t in ts):
            continue
        k0 = stored[set_name]["k0"]
        lib_ids = {t["truth"] for t in lf()}
        for group, sub in (("in the library", [t for t in ts if t["truth"] in lib_ids]),
                           ("not in the library", [t for t in ts if t["truth"] not in lib_ids]),
                           ("all", ts)):
            off, on = scores([(t, k0[key(t)]) for t in sub]), scores([(t, st["runs"][key(t)]) for t in sub])
            summary[(tgt, group)] = (off, on)
            b = "**" if group == "all" else ""
            out.append(f"| {NAMES[tgt]} | {NAMES[lib_name]} ({len(lib_ids)} block types, {len(lf())} crops) | {b}{group}{b} | "
                       f"{on['n']} | {pct(off['exact'], off['n'])} | {b}{pct(on['exact'], on['n'])}{b} | "
                       f"{pct(off['material'], off['n'])} | {pct(on['material'], on['n'])} | "
                       f"{pct(off['shape'], off['n'])} | {pct(on['shape'], on['n'])} |")
    return out, summary


def write_report(payload: dict) -> None:
    rows, _ = table(payload)
    L = ["# Cross-build eval: the corrections library on another build (PR #12)", "",
         "Generated by `python -m eval.run_crossbuild report` from eval/results/results_crossbuild.json and "
         "eval/results/results_learning.json. The builder's existing labels are the library: all 58 Crimson Hearth boxes for "
         "the 41 cherry blossom house boxes, and the reverse. One run per box, memory from the library only (marked "
         "\"confirmed in another build\"), under the similarity gate "
         f"({pmemory.GATE_DISTANCE}) and the frozen memory (6 examples, wording A); F with Claude Fable, effort medium. "
         "\"No memory\" is the stored run on the same boxes (eval/out/LEARNING.md, k = 0). \"In the library\" = the box's "
         "block type is among the other build's labels.", "",
         "**These are two builds by one builder with similar lighting**, and both were used before this PR (PRs "
         "#5-#11). This does not show what the library does for builds by other people, in other light or with other "
         "texture packs. One run per box: a difference of a box or two is within what a second run could change.", ""]
    L += rows + [""]
    for tgt in ("cherry", "crimson"):
        st = payload.get(tgt)
        if not st:
            continue
        recs = [r for r in st["runs"].values() if "error" not in r]
        ex = [len((r.get("memory") or {}).get("examples", [])) for r in recs]
        new = sum(r.get("cost", 0.0) for r in st["runs"].values())
        L.append(f"- {NAMES[tgt]}: {sum(1 for n in ex if n == 0)} of {len(ex)} boxes had no library crop close enough "
                 f"(plain request); {sum(ex) / max(1, len(ex)):.1f} examples per box on average; "
                 f"{sum(1 for r in st['runs'].values() if 'error' in r)} errors; new spend ${new:.2f}.")
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text("\n".join(L) + "\n")
    print(f"Wrote {REPORT.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", default="run", choices=["run", "report"])
    ap.add_argument("--smoke-only", action="store_true")
    a = ap.parse_args()
    try:
        sys.exit(asyncio.run(main(a)))
    except (ConfigError, BudgetExceeded) as e:
        print(f"STOPPED: {e}")
        sys.exit(1)
