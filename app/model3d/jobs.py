"""Build-model jobs for the page: stage A (reconstruct.py, then guesses.py) for the project's screenshots, with
progress per step. Live builds use the app's client (its own ledger and cap); every call is cached on disk, so the
same screenshots in the same order replay for free. In demo mode (APP_DEMO=1) a project holding every screenshot of a
saved build (samples/model3d/<build>/model.json, made by eval/run_model3d.py) replays that saved result step by step,
with no model call.
"""
from __future__ import annotations

import asyncio
import json
import secrets
import time

from app import light
from app.client import BudgetExceeded, ModelClient, ModelError, prepare_image
from app.config import REPO_ROOT, ConfigError
from app.model3d import guesses as G
from app.model3d import reconstruct as RC
from app.model3d import spec as S
from app.model3d import view as V

STEPS = [("views", "Reading each screenshot"), ("spec", "Building the model"),
         ("critique", "Checking the model against the screenshots"), ("rating", "Rating the last round"),
         ("guesses", "Guessing each part's block")]
JOBS: dict[str, dict] = {}
MAX_JOBS = 20
LIVE_DIR = REPO_ROOT / "samples" / "model3d"


def new_job(kind: str) -> dict:
    if len(JOBS) >= MAX_JOBS:
        JOBS.pop(next(iter(JOBS)))
    jid = secrets.token_hex(6)
    JOBS[jid] = {"id": jid, "kind": kind, "status": "running", "started": time.time(),
                 "steps": [{"key": k, "label": l, "i": 0, "n": 0, "done": False} for k, l in STEPS],
                 "model": None, "error": None, "new_cost_usd": 0.0}
    return JOBS[jid]


def _progress(job: dict):
    def say(step: str, i: int, n: int):
        seen = False
        for s in job["steps"]:
            if s["key"] == step:
                s["i"], s["n"], seen = i, n, True
            elif not seen:
                s["done"] = True
        if step == "guesses" and i == n:
            job["steps"][-1]["done"] = True
    return say


async def replay_saved(job: dict, build: str, delay: float = 0.35) -> None:
    """Demo: walk the steps of the saved stage-A run, then return its model (no model call)."""
    say = _progress(job)
    meta = json.loads((V.SAVED_DIR / build / "reconstruct.json").read_text())
    n_rounds = len(meta["ratings"]) - 1
    for step, n in (("views", 1), ("spec", 1), ("critique", max(1, n_rounds)), ("rating", 1), ("guesses", 1)):
        for i in range(n + 1):
            say(step, i, n)
            await asyncio.sleep(delay / max(1, n))
    job["model"] = V.saved_model(build)
    job["model"]["replayed"] = True
    job["status"] = "done"


async def run_live(job: dict, client: ModelClient, shots: list[dict], keys: list[str]) -> None:
    """shots: the server's screenshots ({"img", "gain"}) in the project's order; keys: their ids."""
    say = _progress(job)
    rshots = [RC.Shot(k, None, s["img"].convert("RGB"),
                      prepare_image(light.Correction(s["gain"]).apply(s["img"].convert("RGB")))) for s, k in zip(shots, keys)]
    start = client.spend.read()["total_usd"]
    try:
        r = await RC.reconstruct(client, rshots, None, progress=say)
        spec = r["rounds"][r["kept"]]["spec"]
        spec, _ = await G.guess_all(client, spec, rshots, progress=say)
    except BudgetExceeded as e:
        job["status"], job["error"] = "error", f"The app's spending cap is reached: {e}"
        return
    except (ModelError, ConfigError, S.SpecError) as e:
        job["status"], job["error"] = "error", f"Building the model failed: {e}"
        return
    finally:
        job["new_cost_usd"] = round(client.spend.read()["total_usd"] - start, 4)
    out = LIVE_DIR / f"live_{'_'.join(keys)[:40]}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "model.json").write_text(json.dumps({"screenshot_keys": keys, "kept": r["kept"],
                                                "ratings": [x["rating"] for x in r["rounds"]],
                                                "spec": S.dump(spec)}, indent=1))
    job["model"] = V.page_model(spec, keys)
    job["model"]["saved"] = None
    job["status"] = "done"


def public(job: dict) -> dict:
    return {k: job[k] for k in ("id", "kind", "status", "steps", "model", "error", "new_cost_usd")}
