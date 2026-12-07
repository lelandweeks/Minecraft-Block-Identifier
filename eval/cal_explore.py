"""Exploratory: F + Fable, one run, one calibration click per screenshot, the 58 Crimson Hearth boxes (PR #5's 27
development and 31 held-out boxes). Writes eval/results/results_cal_explore.json; eval/cal_report.py reports it.

    python -m eval.cal_explore [--smoke-only]     # makes model calls for any box not in the disk cache

Budget enforced by SPEND_CEILING_USD in the env."""
import asyncio, json, sys
from app.client import ModelClient
from eval import run_real as rr
from eval.real_sets import dev_boxes, heldout_boxes

OUT = rr.REPO_ROOT / "eval" / "results" / "results_cal_explore.json"
COND = rr.cond_key("F", "claude-fable-5-2", "cal")
AUTO = rr.cond_key("F", "claude-fable-5-2", "auto")
ORDER = ("cobblestone", "andesite", "stone_bricks")
FALLBACK = {"Screenshot_2026-11-02_at_9_14_07_AM": "barrel"}   # no stone box: plainest full-cube texture

def cal_boxes(ts):
    out = {}
    for f in sorted({t["fixture"] for t in ts}):
        mine = sorted((t for t in ts if t["fixture"] == f), key=lambda t: t["id"])
        pick = (next((t for m in ORDER for t in mine if t["material"] == m and t["shape"] == "cube"), None)
                or next((t for m in ORDER for t in mine if t["material"] == m), None)
                or next((t for t in mine if t["truth"] == FALLBACK.get(f)), None))
        assert pick, f
        out[f] = pick
    return out

rr.cal_boxes = cal_boxes          # correction(t, "cal", ts) looks this up

async def main(smoke_only=False):
    ts = dev_boxes() + heldout_boxes()
    cb = cal_boxes(ts)
    for f, t in cb.items():
        c = rr.correction(t, "cal", ts)
        print(f"{f}: calibrate on #{t['id']} {t['truth']} ({t['shape']}); gain {c.gain:.2f} factors {[round(x, 2) for x in c.factors]}")
    scored = [t for t in ts if rr.key(t) != rr.key(cb[t["fixture"]])]
    payload = json.loads(OUT.read_text()) if OUT.is_file() else {"conditions": {}}
    payload["calibration_boxes"] = {f: {"id": t["id"], "truth": t["truth"], "shape": t["shape"]} for f, t in cb.items()}
    store = payload["conditions"].setdefault(COND, {})
    client = ModelClient()
    print(client.spend.summary())
    smoke = scored[::len(scored) // 3][:3]
    b0 = client.spend.read()["total_usd"]
    await rr.run(client, smoke, COND, store, ts, None)
    OUT.write_text(json.dumps(payload, separators=(",", ":")))
    spent = client.spend.read()["total_usd"] - b0
    todo = [t for t in scored if rr.key(t) not in store]
    room = client.spend.ceiling - client.spend.read()["total_usd"]
    proj = spent / 3 * len(todo)
    errs = [store[rr.key(t)]["error"] for t in smoke if "error" in store[rr.key(t)]]
    print(f"Smoke: 3 boxes ${spent:.4f}, {len(errs)} errors. Projected for {len(todo)} more: ${proj:.4f}. Room: ${room:.4f}")
    if smoke_only or errs or proj > room * 0.9:
        print("stopping after smoke"); return
    await rr.run(client, scored, COND, store, ts, None)
    OUT.write_text(json.dumps(payload, separators=(",", ":")))
    print(f"done: {len(scored)} boxes scored set"); print(client.spend.summary())

if __name__ == "__main__":
    asyncio.run(main("--smoke-only" in sys.argv))
