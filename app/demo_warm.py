"""Warm the disk cache for demo mode: run samples/demo_script.json through the app's pipeline (app/demo.py).

    python -m app.demo_warm             # smoke test (first steps), projected cost, then the rest
    python -m app.demo_warm --smoke-only

Uses the app's settings and the app's ledger and cap (cache/app_spend.json, APP_CEILING_USD). Steps run in order:
step i's memory = the corrections of steps before i, cut from the screenshots exactly as the server cuts them.
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from PIL import Image

from app import demo, light, memory, shapes, states
from app.client import BudgetExceeded, ModelClient, ModelError
from app.config import REPO_ROOT, ConfigError, settings
from app.main import app_identify, confirmed_crop, top3_blocks

SMOKE = 3


def shot(path: str) -> dict:
    img = Image.open(REPO_ROOT / path).convert("RGB")
    return {"img": img, "gain": light.exposure_gain(img)}


async def main(a) -> int:
    steps = demo.load()
    if not steps:
        print(f"No script at {demo.SCRIPT.relative_to(REPO_ROOT)}.")
        return 1
    client = ModelClient(ledger="app")
    shots = {s["screenshot"]: shot(s["screenshot"]) for s in steps}
    print(f"{len(steps)} steps; method {settings.app_method}, model {settings.app_model}, {settings.app_votes} runs, "
          f"memory {'on' if settings.app_memory else 'off'}.\n{client.spend.summary()}")
    start = client.spend.read()["total_usd"]
    done_cost = []
    for i, s in enumerate(steps):
        if i == SMOKE:
            spent = client.spend.read()["total_usd"] - start
            per = spent / SMOKE
            room = client.spend.ceiling - client.spend.read()["total_usd"]
            print(f"Smoke test: {SMOKE} steps, ${spent:.4f} new spend. Projected for the other {len(steps) - SMOKE} "
                  f"steps: ${per * (len(steps) - SMOKE):.4f} (at most ${max(done_cost) * (len(steps) - SMOKE):.4f} "
                  f"if every step costs as much as the dearest so far). App cap room: ${room:.4f}.")
            if a.smoke_only:
                return 0
            if max(done_cost) * (len(steps) - SMOKE) > room * 0.9:
                print("STOP: the projected cost does not fit under the app's cap with a 10% margin.")
                return 2
        sh = shots[s["screenshot"]]
        corr = light.Correction(sh["gain"])
        mem = [memory.Confirmed(p["correction"], confirmed_crop(shots[p["screenshot"]]["img"],
                                                                light.Correction(shots[p["screenshot"]]["gain"]), p["box"]))
               for p in steps[:i] if p.get("correction")] if settings.app_memory else []
        before = client.spend.read()["total_usd"]
        try:
            res, cost = await app_identify(client, sh["img"], [float(v) for v in s["box"]], corr, settings.app_method,
                                           None, mem)
        except ModelError as e:
            print(f"step {i + 1}: FAILED: {e}")
            return 2
        done_cost.append(client.spend.read()["total_usd"] - before)
        t3 = [x["block_id"] for x in top3_blocks(res)]
        st = states.state_of(top3_blocks(res)[0]["confidence"], res.get("agreement", 1), res.get("votes", 1),
                             res.get("block_luma", 99) < light.DARK_LUMA)
        print(f"step {i + 1} ({s.get('note', '')}): {res['block_id']} [{states.LABEL[st]}], top 3 {t3}, "
              f"memory {len(mem)}, {'cached' if cost['cached'] else f'new ${done_cost[-1]:.4f}'}"
              + (f"; presenter picks {s['correction']}" if s.get("correction") else ""))
        if s.get("correction") and not shapes.material_of(s["correction"]):
            print(f"  warning: {s['correction']} is not a known block")
    print(f"Warm. New spend ${client.spend.read()['total_usd'] - start:.4f}. {client.spend.summary()}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke-only", action="store_true")
    try:
        sys.exit(asyncio.run(main(ap.parse_args())))
    except (ConfigError, BudgetExceeded, ValueError) as e:
        print(f"STOPPED: {e}")
        sys.exit(1)
