"""Small helpers shared by the eval runners and reports."""
from __future__ import annotations

from app import shapes

EFFORT = "medium"   # effort sent on every eval call (the app's APP_EFFORT default)


def pct(x) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def same_shape(a: str | None, b: str | None) -> bool:
    """cube and pillar both look like a full block; compose() treats them alike."""
    return a == b or (a in shapes.FULL and b in shapes.FULL)


def ledger_usd(client) -> float:
    """All-time spend on the client's ledger (the eval ledger, cache/spend_key2.json, unless set otherwise)."""
    return client.spend.read()["total_usd"]


def room_usd(client) -> float:
    """What is left under the ledger's cap (SPEND_CEILING_USD for the evals)."""
    return client.spend.ceiling - ledger_usd(client)


USAGE_KEYS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def sum_usage(items: list[dict | None]) -> dict:
    tot = {k: 0 for k in USAGE_KEYS}
    for u in items:
        if u:
            for k in USAGE_KEYS:
                tot[k] += u[k]
    return tot


def compact(res: dict, cost: dict) -> dict:
    """One stored run: numbers and block IDs only. Not stored: the options shown to call 2 (= lookup top 10 + call 1's
    guesses), the correction (the same for every box of a screenshot) and any reason text.
    usage = [in, out, cache write, cache read]."""
    u = sum_usage(cost["usage"])
    return {"block_id": res["block_id"], "exact": res["exact"], "material": res["material"],
            "materials_top3": [[m["material"], m.get("confidence"), m.get("distance")] for m in res["materials_top3"]],
            "shape": res["shape"], "shape_confidence": res["shape_confidence"],
            "model_guesses": [[m["material"], m["confidence"]] for m in res["model_guesses"]],
            "material_call": res["material_call"],
            "lookup_top10": [[x["material"], x["distance"]] for x in res["lookup"]["top"]],
            "mask_fill": res["mask_fill"], "block_luma": res["block_luma"],
            "cost": cost["cost"], "cost_at_call": cost["cost_at_call"], "usage": [u[k] for k in USAGE_KEYS]}
