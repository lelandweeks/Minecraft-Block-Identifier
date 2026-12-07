"""Learning-curve eval: does showing the model the builder's confirmed blocks (app/memory.py) help?

Protocol (fixed by the user before any result): put the boxes in a seeded random order; reveal the first k true labels
as confirmed blocks (the crop of each box, with its own screenshot's auto-exposure, and its true block ID); identify
every remaining box with memory on, one run per box (no votes). k = 0 is memory off: the request is byte-identical to
the merged pipeline, so on the development set it comes from the disk cache.

    python -m eval.run_learning                                   # dev, k = 0,10,20, ordering seed 1, frozen settings
    python -m eval.run_learning --n 3 --wording B                 # another example count / wording (dev only)
    python -m eval.run_learning --set heldout --ks 0,5,10,20 --seeds 1,2     # item 7 only
    python -m eval.run_learning --smoke-only                      # smoke test and projection, then stop
    python -m eval.run_learning report                            # rebuild eval/out/LEARNING.md, no API calls

Sets (eval/real_sets.py): dev = the 58 Crimson Hearth boxes; heldout = the second build (item 7 only).
Every run first scores SMOKE boxes, prints the new spend and the projected cost of the rest, and stops if the
projection does not fit what is left of PR #9's budget ($30 of new spend on the eval ledger) or the ledger's ceiling.
Stored (eval/results/results_learning.json): numbers and block IDs only.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
import time

from app import memory as pmemory
from app.client import BudgetExceeded, ModelClient, ModelError
from app.config import REPO_ROOT, ConfigError
from app.pipeline import identify_box
from eval.common import compact
from eval.real_sets import build2_boxes, crimson_boxes
from eval.run_real import correction, image, key

OUT = REPO_ROOT / "eval" / "results" / "results_learning.json"
REPORT = REPO_ROOT / "eval" / "out" / "LEARNING.md"
METHOD, MODEL, EFFORT = "F", "claude-fable-5-2", "medium"
SMOKE = 3
PR9_START_USD = 10.0265   # cache/spend_key2.json when PR #9 started
PR9_BUDGET_USD = 30.0
SETS = {"dev": crimson_boxes, "heldout": build2_boxes}


def ordering(ts: list[dict], seed: int) -> list[dict]:
    out = sorted(ts, key=key)
    random.Random(seed).shuffle(out)
    return out


def cond_key(n: int, wording: str) -> str:
    return f"n={n}|w={wording}"


_mem: dict = {}


def confirmed(t: dict, ts: list[dict]) -> pmemory.Confirmed:
    """A revealed box as a confirmed block: its crop with its screenshot's auto-exposure, and its true block ID."""
    k = key(t)
    if k not in _mem:
        img = correction(t, "auto", ts).apply(image(t))
        _mem[k] = pmemory.Confirmed(t["truth"], img.crop(tuple(int(round(v)) for v in t["box"])), t["fixture"])
    return _mem[k]


def jobs(ts: list[dict], ks: list[int], seeds: list[int]) -> list[tuple]:
    """(seed, k, box, memory boxes). k = 0 once (no memory, the same for every ordering)."""
    out = []
    if 0 in ks:
        out += [(0, 0, t, []) for t in sorted(ts, key=key)]
    for s in seeds:
        o = ordering(ts, s)
        for k in (k for k in ks if k > 0):
            out += [(s, k, t, o[:k]) for t in o[k:]]
    return out


def slot(store: dict, cond: str, seed: int, k: int) -> dict:
    if k == 0:
        return store.setdefault("k0", {})
    return store.setdefault("runs", {}).setdefault(cond, {}).setdefault(f"seed={seed}", {}).setdefault(f"k={k}", {})


async def run_jobs(client: ModelClient, js: list[tuple], store: dict, cond: str, n: int, wording: str,
                   ts: list[dict]) -> None:
    async def one(j):
        seed, k, t, mem_ts = j
        sl = slot(store, cond, seed, k)
        if key(t) in sl:
            return
        mem = [confirmed(m, ts) for m in mem_ts] or None
        try:
            res, cost = await identify_box(client, image(t), t["box"], METHOD, EFFORT,
                                           correction=correction(t, "auto", ts), model=MODEL, memory=mem,
                                           memory_n=n, memory_wording=wording)
        except BudgetExceeded:
            raise
        except ModelError as e:
            sl[key(t)] = {"error": str(e), "cost": 0.0, "cost_at_call": 0.0}
            return
        sl[key(t)] = {**compact(res, cost), "memory": res["memory"]}
    todo = [j for j in js if key(j[2]) not in slot(store, cond, j[0], j[1])]
    if todo:
        await one(todo[0])   # one call first, so the cached prompt prefix is written once
    await asyncio.gather(*(one(j) for j in todo[1:]))


def pr9_spent(client: ModelClient) -> float:
    return client.spend.read()["total_usd"] - PR9_START_USD


async def main(a) -> int:
    payload = json.loads(OUT.read_text()) if OUT.is_file() else {}
    if a.cmd == "report":
        write_report(payload)
        return 0
    if a.set == "heldout" and not a.heldout_ok:
        print("The held-out set is for item 7 only: pass --heldout-ok to run it.")
        return 1
    ts = SETS[a.set]()
    ks = [int(x) for x in a.ks.split(",")]
    seeds = [int(x) for x in a.seeds.split(",")]
    cond = cond_key(a.n, a.wording)
    store = payload.setdefault(a.set, {})
    store.setdefault("meta", {}).update({"n_boxes": len(ts), "method": METHOD, "model": MODEL, "effort": EFFORT})
    client = ModelClient()
    js = jobs(ts, ks, seeds)
    print(f"[{a.set}] {len(ts)} boxes, k = {ks}, orderings {seeds}, memory {cond}: {len(js)} box runs.\n"
          f"{client.spend.summary()}\nPR #9 new spend so far: ${pr9_spent(client):.4f} of ${PR9_BUDGET_USD:.2f}.")
    # k = 0 first on the development set: those requests are byte-identical to cached ones (no spend expected).
    if a.set == "dev" and 0 in ks:
        before = client.spend.read()["total_usd"]
        await run_jobs(client, [j for j in js if j[1] == 0], store, cond, a.n, a.wording, ts)
        OUT.write_text(json.dumps(payload, separators=(",", ":")))
        print(f"k = 0 (memory off): {len(ts)} boxes, new spend ${client.spend.read()['total_usd'] - before:.4f} "
              "(expected $0: cached).")
    todo = [j for j in js if key(j[2]) not in slot(store, cond, j[0], j[1])]
    if not todo:
        print("Nothing left to run.")
        write_report(payload)
        return 0
    smoke = todo[:: max(1, len(todo) // SMOKE)][:SMOKE]
    before = client.spend.read()["total_usd"]
    await run_jobs(client, smoke, store, cond, a.n, a.wording, ts)
    OUT.write_text(json.dumps(payload, separators=(",", ":")))
    spent = client.spend.read()["total_usd"] - before
    recs = [slot(store, cond, j[0], j[1])[key(j[2])] for j in smoke]
    per = spent / len(smoke) if spent > 0 else sum(r.get("cost_at_call", 0.0) for r in recs) / len(smoke)
    left = [j for j in todo if key(j[2]) not in slot(store, cond, j[0], j[1])]
    projected = per * len(left)
    room_pr9 = PR9_BUDGET_USD - pr9_spent(client)
    room = min(room_pr9, client.spend.ceiling - client.spend.read()["total_usd"])
    errs = [r["error"] for r in recs if "error" in r]
    print(f"Smoke test: {len(smoke)} box runs, ${spent:.4f} new spend (${per:.5f} per run), {len(errs)} errors. "
          f"Projected for the other {len(left)} runs: ${projected:.4f}. PR #9 room left: ${room_pr9:.4f} "
          f"(ledger room ${client.spend.ceiling - client.spend.read()['total_usd']:.4f}).")
    for e in errs[:3]:
        print(f"  error: {e}")
    if a.smoke_only:
        return 0
    if errs and len(errs) == len(smoke):
        print("STOP: every smoke-test run failed.")
        return 2
    if projected > room * 0.9:
        print("STOP: the projected cost does not fit the remaining budget with a 10% margin.")
        return 2
    t0 = time.time()
    await run_jobs(client, left, store, cond, a.n, a.wording, ts)
    OUT.write_text(json.dumps(payload, separators=(",", ":")))
    print(f"Done in {time.time() - t0:.0f}s. {client.spend.summary()}\nPR #9 new spend: ${pr9_spent(client):.4f}.")
    if a.set == "dev":   # held-out numbers are printed only by the report, after the whole item-7 run
        write_report(payload)
    return 0


# ---------- scoring ----------

def scores(pairs: list[tuple[dict, dict]]) -> dict:
    """pairs = (box, record). Errors count as wrong."""
    n = len(pairs)
    ok = [(t, r) for t, r in pairs if "error" not in r]
    if not n:
        return {"n": 0}
    return {"n": n, "errors": n - len(ok),
            "exact": sum(r["block_id"] == t["truth"] for t, r in ok),
            "material": sum(r["material"] == t["material"] for t, r in ok),
            "shape": sum(r["shape"] == t["shape"] for t, r in ok),
            "material_top3": sum(any(m[0] == t["material"] for m in r["materials_top3"]) for t, r in ok),
            "cost": sum(r.get("cost_at_call", 0.0) for _, r in pairs)}


def curve(store: dict, ts: list[dict], cond: str, seed: int, ks: list[int]) -> list[dict]:
    """Per k: the memory run on the remaining boxes, memory off (k = 0) on the same boxes, the split by whether the
    box's block type was already confirmed, and the no-model baseline."""
    o = ordering(ts, seed)
    k0 = store.get("k0", {})
    out = []
    for k in ks:
        rem, conf_ids = o[k:], {t["truth"] for t in o[:k]}
        sl = k0 if k == 0 else store.get("runs", {}).get(cond, {}).get(f"seed={seed}", {}).get(f"k={k}", {})
        if any(key(t) not in sl for t in rem) or any(key(t) not in k0 for t in rem):
            continue
        row = {"k": k, "seed": seed, "n": len(rem)}
        for name, sub in (("all", rem), ("seen", [t for t in rem if t["truth"] in conf_ids]),
                          ("unseen", [t for t in rem if t["truth"] not in conf_ids])):
            row[name] = scores([(t, sl[key(t)]) for t in sub])
            row[name + "_k0"] = scores([(t, k0[key(t)]) for t in sub])
        if k:
            row["baseline"] = sum((sl[key(t)].get("memory") or {}).get("nearest_confirmed") == t["truth"] for t in rem)
            row["baseline_seen"] = sum((sl[key(t)].get("memory") or {}).get("nearest_confirmed") == t["truth"]
                                       for t in rem if t["truth"] in conf_ids)
        out.append(row)
    return out


def pct(a: int, n: int) -> str:
    return f"{a}/{n} ({100 * a / n:.1f}%)" if n else "–"


def table(rows: list[dict], label: str) -> list[str]:
    out = [f"| k | Boxes scored | Exact | Material | Shape | Material top 3 | Exact, memory off (same boxes) | "
           f"No-model baseline (nearest confirmed) | Cost |", "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        a, z = r["all"], r["all_k0"]
        out.append(f"| {r['k']} | {r['n']} | **{pct(a['exact'], a['n'])}** | {pct(a['material'], a['n'])} | "
                   f"{pct(a['shape'], a['n'])} | {pct(a['material_top3'], a['n'])} | {pct(z['exact'], z['n'])} | "
                   f"{pct(r['baseline'], r['n']) if r['k'] else '–'} | ${a['cost']:.2f} |")
    out += ["", f"Split by whether the box's block type was already confirmed ({label}):", "",
            "| k | Already confirmed: boxes | exact, memory on | exact, memory off | baseline | "
            "Not yet confirmed: boxes | exact, memory on | exact, memory off |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if not r["k"]:
            continue
        s, s0, u, u0 = r["seen"], r["seen_k0"], r["unseen"], r["unseen_k0"]
        out.append(f"| {r['k']} | {s['n']} | {pct(s['exact'], s['n'])} | {pct(s0['exact'], s0['n'])} | "
                   f"{pct(r['baseline_seen'], s['n'])} | {u['n']} | {pct(u['exact'], u['n'])} | {pct(u0['exact'], u0['n'])} |")
    return out


CHOICE_RULE = ("Rule, set before the variants were run: the most exact answers over k = 10 and k = 20 together "
               "(ordering seed 1); a tie goes to fewer examples (cheaper), then to wording A.")


def choice(store: dict, ts: list[dict]) -> list[str]:
    """Item 5's tuning table: example count and wording, development set only."""
    out = ["### Choosing the example count and wording", "", CHOICE_RULE, "",
           "| Memory | Exact at k = 10 | Exact at k = 20 | Total (86 runs) | Cost per run |", "|---|---|---|---|---|"]
    best = None
    for cond in store["runs"]:
        rows = {r["k"]: r for r in curve(store, ts, cond, 1, [10, 20])}
        if set(rows) != {10, 20}:
            continue
        tot = rows[10]["all"]["exact"] + rows[20]["all"]["exact"]
        cost = (rows[10]["all"]["cost"] + rows[20]["all"]["cost"]) / (rows[10]["n"] + rows[20]["n"])
        n, w = (x.split("=")[1] for x in cond.split("|"))
        out.append(f"| {int(n)} examples, wording {w} | {rows[10]['all']['exact']} of {rows[10]['n']} | "
                   f"{rows[20]['all']['exact']} of {rows[20]['n']} | **{tot}** | ${cost:.4f} |")
        rank = (-tot, int(n), w != "A", w)
        if best is None or rank < best[0]:
            best = (rank, int(n), w)
    out += ["", f"Frozen: **{best[1]} examples, wording {best[2]}** (app/memory.py N_EXAMPLES, DEFAULT_WORDING). The "
            "three differ by at most 1 box of 86, which is within noise: the choice is a tie-break, not evidence that "
            "one is better. Wording A and B are in app/memory.py WORDING.", ""]
    return out


def write_report(payload: dict) -> None:
    lines = ["# Learning from confirmed blocks: learning curve", "",
             "Generated by `python -m eval.run_learning report` from eval/results/results_learning.json. F with Claude Fable, "
             "effort medium, one run per box (no votes). Protocol: seeded random order; the first k true labels are "
             "revealed as confirmed blocks; every remaining box is identified with memory on. k = 0 = memory off "
             "(the merged pipeline). \"Memory off (same boxes)\" is the k = 0 answer on exactly the boxes scored at "
             "that k, so the two columns compare like with like. The no-model baseline answers with the block of the "
             "confirmed crop nearest by colour.", ""]
    for set_name, title in (("dev", "Development: 58 Crimson Hearth boxes"), ("heldout", "Held-out: second build")):
        store = payload.get(set_name)
        if not store:
            continue
        ts = SETS[set_name]()
        lines += [f"## {title}", ""]
        if set_name == "dev" and len(store.get("runs", {})) > 1:
            lines += choice(store, ts)
        for cond in store.get("runs", {}):
            for seed_key in store["runs"][cond]:
                seed = int(seed_key.split("=")[1])
                ks = sorted([0] + [int(x.split("=")[1]) for x in store["runs"][cond][seed_key]])
                rows = curve(store, ts, cond, seed, ks)
                if not rows:
                    continue
                lines += [f"### Memory {cond.replace('|', ', ')}, ordering seed {seed}", ""] + table(rows, cond) + [""]
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text("\n".join(lines) + "\n")
    print(f"Wrote {REPORT.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", default="run", choices=["run", "report"])
    ap.add_argument("--set", default="dev", choices=["dev", "heldout"])
    ap.add_argument("--ks", default="0,10,20")
    ap.add_argument("--seeds", default="1")
    ap.add_argument("--n", type=int, default=pmemory.N_EXAMPLES)
    ap.add_argument("--wording", default=pmemory.DEFAULT_WORDING, choices=sorted(pmemory.WORDING))
    ap.add_argument("--smoke-only", action="store_true")
    ap.add_argument("--heldout-ok", action="store_true")
    a = ap.parse_args()
    try:
        sys.exit(asyncio.run(main(a)))
    except (ConfigError, BudgetExceeded) as e:
        print(f"STOPPED: {e}")
        sys.exit(1)
