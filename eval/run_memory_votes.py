"""The app's real default, measured once: memory on (6 examples, wording A), 3 runs per box with the app's vote,
on the second build at k = 10, ordering seed 1 (the same boxes and the same revealed blocks as eval/out/LEARNING.md).

    python -m eval.run_memory_votes --heldout-ok     # smoke test and projection, then the rest
    python -m eval.run_memory_votes report           # print the result, no API calls

Run 1 of the 3 is the request the one-run learning curve already made (sample 0), so it comes from the disk cache;
runs 2 and 3 are samples 1 and 2, as in the app (app/pipeline.identify_box_voted). The vote is app/pipeline.vote
with the app's rule. Compared against the one-run memory result on the same 31 boxes (eval/results/results_learning.json)
and the default without memory (3 runs, eval/results/results_build2.json).
Stored: eval/results/results_memory_votes.json (numbers and block IDs only).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys

from app import light, pipeline
from app.client import BudgetExceeded, ModelClient, ModelError
from app.config import REPO_ROOT, ConfigError
from app.main import top3_blocks
from eval import run_learning as rl
from eval.common import compact
from eval.real_sets import build2_boxes
from eval.run_evals6 import runs_for, voted
from eval.run_real import correction, image, key
from app.states import state_of

OUT = REPO_ROOT / "eval" / "results" / "results_memory_votes.json"
K, SEED, VOTES = 10, 1, 3
COND = rl.cond_key(6, "A")
# PR #10: $8 of new spend on the active key, both ledgers together. Key total when it started:
# eval ledger $33.5798 + app ledger $1.5203.
PR10_START_USD = 33.5798 + 1.5203
PR10_BUDGET_USD = 8.0


def key_total() -> float:
    return sum(json.loads(p.read_text())["total_usd"] for p in
               (REPO_ROOT / "cache" / "spend_key2.json", REPO_ROOT / "cache" / "app_spend.json"))


def to_result(r: dict) -> dict:
    """A stored compact run back into the shape pipeline.vote reads."""
    return {"material": r["material"], "shape": r["shape"], "block_id": r["block_id"], "unsure_reasons": [],
            "materials_top3": [{"material": m[0], "confidence": m[1]} for m in r["materials_top3"]],
            "shape_confidence": r["shape_confidence"], "block_luma": r["block_luma"]}


async def run(client: ModelClient, jobs: list[tuple], store: dict, ts: list[dict]) -> None:
    async def one(j):
        s, t, mem_ts = j
        sl = store.setdefault(f"s={s}", {})
        if key(t) in sl:
            return
        mem = [rl.confirmed(m, ts) for m in mem_ts]
        try:
            res, cost = await pipeline.identify_box(client, image(t), t["box"], rl.METHOD, rl.EFFORT,
                                                    correction=correction(t, "auto", ts), model=rl.MODEL, memory=mem,
                                                    sample=s)
        except BudgetExceeded:
            raise
        except ModelError as e:
            sl[key(t)] = {"error": str(e), "cost": 0.0, "cost_at_call": 0.0}
            return
        sl[key(t)] = compact(res, cost)
    todo = [j for j in jobs if key(j[1]) not in store.get(f"s={j[0]}", {})]
    if todo:
        await one(todo[0])
    await asyncio.gather(*(one(j) for j in todo[1:]))


def summarize(store: dict, ts: list[dict]) -> dict:
    o = rl.ordering(ts, SEED)
    rem = o[K:]
    one_run = json.loads((REPO_ROOT / "eval" / "results" / "results_learning.json").read_text())["heldout"]["runs"][COND][
        f"seed={SEED}"][f"k={K}"]
    default = runs_for("heldout")
    rows, n_err = [], 0
    for t in rem:
        rs = [store.get(f"s={s}", {}).get(key(t)) for s in range(VOTES)]
        if any(r is None for r in rs):
            raise SystemExit(f"{key(t)} has not run yet.")
        if any("error" in r for r in rs):
            n_err += 1
            rows.append({"box": key(t), "answer": None})
            continue
        v = pipeline.vote([to_result(r) for r in rs], pipeline.unsure_rule(rl.METHOD, rl.MODEL, VOTES))
        v["top3_blocks"] = top3_blocks(v)
        off = voted(default[key(t)])
        rows.append({"box": key(t), "truth": t["truth"], "answer": v["block_id"], "agreement": v["agreement"],
                     "score": v["top3_blocks"][0]["confidence"], "block_luma": v["block_luma"],
                     "state": state_of(v["top3_blocks"][0]["confidence"], v["agreement"], v["votes"],
                                       v["block_luma"] < light.DARK_LUMA),
                     "one_run": one_run[key(t)].get("block_id"), "off_3runs": off["block_id"]})
    ok = [r for r in rows if r["answer"]]
    return {"set": "heldout", "k": K, "seed": SEED, "votes": VOTES, "memory": COND, "n": len(rem), "errors": n_err,
            "exact_3runs_memory": sum(r["answer"] == r["truth"] for r in ok),
            "exact_1run_memory": sum(r["one_run"] == r["truth"] for r in ok),
            "exact_3runs_no_memory": sum(r["off_3runs"] == r["truth"] for r in ok),
            "cost": sum(store.get(f"s={s}", {}).get(key(t), {}).get("cost_at_call", 0.0)
                        for s in range(VOTES) for t in rem),
            "new_cost": sum(store.get(f"s={s}", {}).get(key(t), {}).get("cost", 0.0)
                            for s in range(VOTES) for t in rem),
            "per_box": rows}


async def main(a) -> int:
    payload = json.loads(OUT.read_text()) if OUT.is_file() else {}
    ts = build2_boxes()
    if a.cmd == "report":
        s = summarize(payload["runs"], ts)
        print(json.dumps({k: v for k, v in s.items() if k != "per_box"}, indent=1))
        return 0
    if not a.heldout_ok:
        print("Held-out set: pass --heldout-ok.")
        return 1
    store = payload.setdefault("runs", {})
    o = rl.ordering(ts, SEED)
    jobs = [(s, t, o[:K]) for s in range(VOTES) for t in o[K:]]
    client = ModelClient()
    print(f"{len(jobs)} box runs ({len(o) - K} boxes x {VOTES}). Key spend so far this PR: "
          f"${key_total() - PR10_START_USD:.4f} of ${PR10_BUDGET_USD:.2f}.")
    # Sample 0 first: byte-identical to the one-run learning curve, expected from the cache.
    before = key_total()
    await run(client, [j for j in jobs if j[0] == 0], store, ts)
    OUT.write_text(json.dumps(payload, separators=(",", ":")))
    print(f"Run 1 (sample 0): new spend ${key_total() - before:.4f} (expected $0: cached).")
    left = [j for j in jobs if key(j[1]) not in store.get(f"s={j[0]}", {})]
    if left:
        smoke = left[:3]
        before = key_total()
        await run(client, smoke, store, ts)
        OUT.write_text(json.dumps(payload, separators=(",", ":")))
        per = (key_total() - before) / len(smoke)
        rest = [j for j in left if key(j[1]) not in store.get(f"s={j[0]}", {})]
        room = min(PR10_BUDGET_USD - (key_total() - PR10_START_USD),
                   client.spend.ceiling - client.spend.read()["total_usd"])
        print(f"Smoke: {len(smoke)} runs, ${per:.5f} per run. Projected for the other {len(rest)}: "
              f"${per * len(rest):.4f}. Room: ${room:.4f}.")
        if per * len(rest) > room * 0.9:
            print("STOP: projected cost does not fit with a 10% margin.")
            return 2
        await run(client, rest, store, ts)
        OUT.write_text(json.dumps(payload, separators=(",", ":")))
    s = summarize(store, ts)
    payload["summary"] = s
    OUT.write_text(json.dumps(payload, separators=(",", ":")))
    print(json.dumps({k: v for k, v in s.items() if k != "per_box"}, indent=1))
    print(f"Key spend this PR: ${key_total() - PR10_START_USD:.4f}.")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", default="run", choices=["run", "report"])
    ap.add_argument("--heldout-ok", action="store_true")
    try:
        sys.exit(asyncio.run(main(ap.parse_args())))
    except (ConfigError, BudgetExceeded) as e:
        print(f"STOPPED: {e}")
        sys.exit(1)
