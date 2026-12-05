"""Warm the disk cache for demo mode: run samples/demo_script.json through the app's pipeline (app/demo.py).

    python -m app.demo_warm             # smoke test (first steps), projected cost, then the rest
    python -m app.demo_warm --smoke-only
    python -m app.demo_warm --recheck [--smoke-only] [--max-usd X]   # the script's re-check step (PR #12)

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
from app.main import app_identify, confirmed_crop, shot_correction, top3_blocks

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


def recheck_requests(step: dict) -> tuple[dict, list[memory.Confirmed], list[tuple]]:
    """The requests the page sends when the presenter follows the re-check step: the project's confirmed blocks (its
    marker picks, the step's picks, then any part picks saved in the project) as memory, cut from the screenshots as
    the server cuts them, and one request per unconfirmed marker (the app's runs) and unconfirmed 3D part (1 run)."""
    from app import projects, recheck
    proj = projects.load(step["project"])
    shots = {}
    for sd in proj["screenshots"]:
        img = Image.open(projects.shot_path(step["project"], sd["key"])).convert("RGB")
        shots[sd["key"]] = {"img": img, "gain": light.exposure_gain(img), "raw": sd.get("correction")}
    fix = {int(c["marker"]): c["block_id"] for c in step.get("marker_corrections", [])}
    pfix = {int(c["part"]): c["block_id"] for c in step.get("part_corrections", [])}
    model = (proj.get("model3d") or {})
    pfix = {**{int(k): v["block_id"] for k, v in (model.get("fixes") or {}).items()}, **pfix}
    mem, todo = [], []

    def cut(key, box):
        sh = shots[key]
        return confirmed_crop(sh["img"], shot_correction(sh, sh["raw"]), [float(v) for v in box])
    for m in proj["markers"]:
        b = fix.get(m["id"]) or (m.get("fix") or {}).get("block_id")
        if b:
            mem.append(memory.Confirmed(b, cut(m["shot"], m["box"]), m["shot"]))
        elif m.get("state") == "done" and (m.get("result") or {}).get("top3_blocks"):
            todo.append(("marker", m["id"], m["shot"], m["box"], settings.app_votes))
    parts = (model.get("data") or {}).get("parts", [])
    for p in parts:
        b = p.get("best") or {}
        if not b.get("box") or b.get("shot") not in shots:
            continue
        if p["i"] in pfix:
            mem.append(memory.Confirmed(pfix[p["i"]], cut(b["shot"], b["box"]), b["shot"]))
        elif p.get("state") != "unknown":
            todo.append(("part", p["i"], b["shot"], b["box"], recheck.PART_VOTES))
    return shots, mem, todo


async def warm_recheck(a) -> int:
    step = demo.recheck_step()
    if not step:
        print("demo_script.json has no recheck step.")
        return 1
    client = ModelClient(ledger="app")
    shots, mem, todo = recheck_requests(step)
    print(f"Re-check step on {step['project']}: {len(mem)} confirmed blocks as memory, {len(todo)} boxes "
          f"({sum(t[4] for t in todo)} runs).\n{client.spend.summary()}")
    start = client.spend.read()["total_usd"]

    async def one(t):
        kind, i, key, box, votes = t
        sh = shots[key]
        res, cost = await app_identify(client, sh["img"], [float(v) for v in box], shot_correction(sh, sh["raw"]),
                                       settings.app_method, {"img": sh["img"], "gain": sh["gain"]}, mem, votes=votes)
        return kind, i, res, cost
    smoke = [await one(t) for t in todo[:SMOKE]]
    spent = client.spend.read()["total_usd"] - start
    # per box: the smoke boxes' full price when they were first made (a cached smoke box would otherwise project $0)
    per = max(spent, sum(c["cost_at_call"] for *_, c in smoke)) / max(1, len(smoke))
    projected = per * (len(todo) - len(smoke))
    room = client.spend.ceiling - client.spend.read()["total_usd"]
    print(f"Smoke test: {len(smoke)} boxes, ${spent:.4f} new spend. Projected for the other {len(todo) - len(smoke)} "
          f"(if none is cached): "
          f"${projected:.4f}. App cap room ${room:.4f}" + (f", allowed ${a.max_usd:.4f}." if a.max_usd else "."))
    if a.smoke_only:
        return 0
    if projected > room * 0.9 or (a.max_usd and spent + projected > a.max_usd):
        print("STOP: the projected cost does not fit.")
        return 2
    rest = await asyncio.gather(*(one(t) for t in todo[len(smoke):]))
    cached = sum(1 for *_, c in [*smoke, *rest] if c["cached"])
    changed = sum(1 for kind, i, res, _ in [*smoke, *rest] if kind == "part"
                  and res["block_id"] != next((o["block_id"] for o in next(p for p in projects_parts(step) if p["i"] == i)["options"]), None))
    print(f"Warm: {len(todo)} boxes ({cached} were already cached). Parts whose first guess changes: {changed}. "
          f"New spend ${client.spend.read()['total_usd'] - start:.4f}. {client.spend.summary()}")
    return 0


def projects_parts(step: dict) -> list[dict]:
    from app import projects
    return ((projects.load(step["project"]).get("model3d") or {}).get("data") or {}).get("parts", [])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke-only", action="store_true")
    ap.add_argument("--recheck", action="store_true", help="warm the script's re-check step instead of its boxes")
    ap.add_argument("--max-usd", type=float, default=0.0, help="stop if the projected new spend is above this")
    try:
        a = ap.parse_args()
        sys.exit(asyncio.run(warm_recheck(a) if a.recheck else main(a)))
    except (ConfigError, BudgetExceeded, ValueError) as e:
        print(f"STOPPED: {e}")
        sys.exit(1)
