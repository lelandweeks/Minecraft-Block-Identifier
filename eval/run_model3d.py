"""Stage A of the 3D model (PR #11): reconstruction spike on the two builds, no UI.

    python -m eval.run_model3d smoke                      # call 1 on one screenshot; projected cost of the stage
    python -m eval.run_model3d reconstruct --build cherry # A2: calls 1, 2, critique rounds (cached on disk)
    python -m eval.run_model3d guesses --build cherry     # A3: identify pipeline per part (smoke on one part first)
    python -m eval.run_model3d render --build cherry      # images of the kept round: 4 corners and the top

Outputs go to samples/model3d/<build>/ (git-ignored). Spend: $25 of new spend on the active key for PR #11, both
ledgers together; every spending command prints its projection first and refuses to start when the projection does
not fit in what is left.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys

from app.client import BudgetExceeded, ModelClient, ModelError
from app.config import REPO_ROOT
from app.model3d import guesses as G
from app.model3d import reconstruct as RC
from app.model3d import render as R
from app.model3d import spec as S

SAMPLES = REPO_ROOT / "samples"
OUT = SAMPLES / "model3d"
CRIMSON = ["Screenshot_2026-11-02_at_9_13_28_AM", "Screenshot_2026-11-02_at_9_13_36_AM",
           "Screenshot_2026-11-02_at_9_13_43_AM", "Screenshot_2026-11-02_at_9_13_51_AM",
           "Screenshot_2026-11-02_at_9_13_59_AM", "Screenshot_2026-11-02_at_9_14_07_AM",
           "Screenshot_2026-11-02_at_9_14_13_AM", "IMG_0628"]
CHERRY = ["Screenshot_2026-12-04_at_7_39_35_PM", "Screenshot_2026-12-04_at_7_39_44_PM",
          "Screenshot_2026-12-04_at_7_39_53_PM", "Screenshot_2026-12-04_at_7_40_02_PM",
          "Screenshot_2026-12-04_at_7_40_12_PM"]
BUILDS = {"crimson": CRIMSON, "cherry": CHERRY}

# PR #11: $25 of new spend on the active key, both ledgers together. Key total when it started:
# eval ledger $36.4174 + app ledger $1.5203.
PR11_START_USD = 36.417433200000005 + 1.5203481649999995
PR11_BUDGET_USD = 25.0
FABLE_IN, FABLE_OUT = 8.0 / 1e6, 40.0 / 1e6
# For projections only: measured on the cherry run (the first reconstruction) where noted.
ASSUME_SPEC_OUT_TOKENS = 36_000   # measured on cherry: 38,073, 45,564 and 22,833
ASSUME_RATE_OUT_TOKENS = 2_000    # measured on cherry: 1,647
ASSUME_SPEC_JSON_TOKENS = 10_000


def key_total() -> float:
    return sum(json.loads(p.read_text())["total_usd"] for p in
               (REPO_ROOT / "cache" / "spend_key2.json", REPO_ROOT / "cache" / "app_spend.json"))


def spent() -> float:
    return key_total() - PR11_START_USD


def left() -> float:
    return PR11_BUDGET_USD - spent()


def shots_of(build: str) -> list[RC.Shot]:
    return [RC.load_shot(SAMPLES / f"real_{n}.png", n) for n in BUILDS[build]]


def image_tokens(w: int, h: int) -> int:
    return math.ceil(w / 28) * math.ceil(h / 28)


def project_reconstruct(shots: list[RC.Shot], call1_usd: float, rounds: int = RC.ROUNDS) -> dict:
    shots_tok = sum(image_tokens(*s.sent.size) + 20 for s in shots)
    system_tok = 1_600
    renders_tok = len(shots) * (image_tokens(RC.RENDER_SIZE, RC.RENDER_SIZE) + 30)
    spec_in = (system_tok + shots_tok + 300 * len(shots)) * FABLE_IN
    crit_in = (system_tok + shots_tok + ASSUME_SPEC_JSON_TOKENS + renders_tok) * FABLE_IN
    out = {"call1": call1_usd * len(shots),
           "call2": spec_in + ASSUME_SPEC_OUT_TOKENS * FABLE_OUT,
           "critique": rounds * (crit_in + ASSUME_SPEC_OUT_TOKENS * FABLE_OUT),
           "rating": crit_in + ASSUME_RATE_OUT_TOKENS * FABLE_OUT}
    out["total"] = sum(out.values())
    return out


def _print_budget(label: str, projected: float) -> bool:
    print(f"[budget] PR #11 spent ${spent():.4f} of ${PR11_BUDGET_USD:.2f}, left ${left():.4f}; "
          f"{label} projected ${projected:.4f}")
    if projected > left():
        print("[budget] projection does not fit in what is left: not starting.")
        return False
    return True


async def cmd_smoke(a) -> int:
    shots = shots_of(a.build)
    client = ModelClient()
    d, res = await RC.call1(client, shots[0])
    c = 0.0 if res.cached else res.cost_usd
    print(f"[smoke] call 1 on {shots[0].name}: side={d['side']} elevation={d['elevation_deg']} "
          f"size={d['visible_size']} cost ${res.cost_usd:.4f} (cached={res.cached}, out {res.usage['output_tokens']} tok)")
    print(f"        features: {d['features'][:6]}")
    for b in BUILDS:
        p = project_reconstruct(shots_of(b), res.cost_usd)
        print(f"[projection] {b}: " + ", ".join(f"{k} ${v:.3f}" for k, v in p.items()))
    print(f"[smoke] new spend ${c:.4f}")
    _print_budget("nothing more in this command", 0.0)
    return 0


async def cmd_reconstruct(a) -> int:
    shots = shots_of(a.build)
    p = project_reconstruct(shots, a.call1_usd)
    if not _print_budget(f"reconstruct {a.build}", p["total"]):
        return 1
    client = ModelClient()
    out_dir = OUT / a.build

    def say(step, i, n):
        print(f"  [{a.build}] {step} {i}/{n}  (PR #11 spent ${spent():.4f})", flush=True)
    try:
        r = await RC.reconstruct(client, shots, out_dir, rounds=a.rounds, progress=say,
                                 critique_max_tokens=a.critique_max_tokens)
    except BudgetExceeded as e:
        print(f"[budget] {e}")
        return 1
    for i, x in enumerate(r["rounds"]):
        c = S.counts(x["spec"])
        print(f"  round {i}: rating {x['rating']}, parts {c['parts']} (unknown {c['unknown_parts']}), blocks "
              f"{c['blocks']} (unknown {c['unknown_blocks']}), warnings {len(x['warnings'])}, cost ${x['cost']:.4f}")
    print(f"  kept round {r['kept']}; new spend this run ${r['cost']:.4f}")
    (out_dir / "reconstruct.json").write_text(json.dumps({
        "kept": r["kept"], "views_call1": r["views"], "cost_usd": r["cost"], "rounds_asked": a.rounds,
        "critique_max_tokens": a.critique_max_tokens,
        "ratings": [x["rating"] for x in r["rounds"]]}, indent=1))
    _print_budget("done", 0.0)
    return 0


def kept_spec(build: str) -> tuple[S.BuildSpec, dict]:
    meta = json.loads((OUT / build / "reconstruct.json").read_text())
    return RC.load_round(OUT / build / f"round{meta['kept']}.json")


async def cmd_guesses(a) -> int:
    spec, meta = kept_spec(a.build)
    shots = shots_of(a.build)
    client = ModelClient()
    todo = [i for i, p in enumerate(spec.parts) if p.evidence]
    with_box = [i for i in todo if G.best_evidence(spec.parts[i]) is not None]
    print(f"[guesses] {a.build}: kept round {meta['round']}, {len(spec.parts)} parts, {len(todo)} with evidence, "
          f"{len(with_box)} with a block box")
    if not with_box:
        return 1
    corrections = [G.light.Correction(G.light.exposure_gain(s.img)) for s in shots]
    first = spec.parts[with_box[0]]
    g = await G.guess_part(client, first, shots, corrections)
    per = g.get("cost_at_call") or g["cost"]
    print(f"[smoke] part '{first.name}': {g['block_id']} score {g['score']} state {g['state']} "
          f"cost ${per:.4f} (new ${g['cost']:.4f})")
    if not _print_budget(f"guesses for {len(with_box) - 1} more parts", per * (len(with_box) - 1)):
        return 1
    spec, cost = await G.guess_all(client, spec, shots,
                                   lambda s, i, n: print(f"  {s} {i}/{n}", flush=True) if i % 10 == 0 or i == n else None)
    out = OUT / a.build / "model.json"
    c = S.counts(spec)
    states = {k: sum(1 for p in spec.parts if p.state == k) for k in S.STATES}
    out.write_text(json.dumps({"round": meta["round"], "counts": c, "states": states, "new_cost_usd": cost,
                               "spec": S.dump(spec)}, indent=1))
    print(f"[guesses] states {states}; new spend ${cost + g['cost']:.4f}; saved {out.relative_to(REPO_ROOT)}")
    _print_budget("done", 0.0)
    return 0


def cmd_render(a) -> int:
    spec, _ = kept_spec(a.build) if a.round is None else RC.load_round(OUT / a.build / f"round{a.round}.json")
    if (OUT / a.build / "model.json").is_file() and a.round is None:
        spec, _ = RC.load_round(OUT / a.build / "model.json")
    for stem, side, el in R.corner_views():
        path = OUT / a.build / f"model_{stem}.png"
        R.render(spec, side, el, 768).save(path)
        print(path.relative_to(REPO_ROOT))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["smoke", "reconstruct", "guesses", "render"])
    ap.add_argument("--build", choices=list(BUILDS), default="cherry")
    ap.add_argument("--rounds", type=int, default=RC.ROUNDS)
    ap.add_argument("--round", type=int, default=None)
    ap.add_argument("--critique-max-tokens", type=int, default=RC.SPEC_MAX_TOKENS)
    ap.add_argument("--call1-usd", type=float, default=0.05, help="measured call 1 cost (from smoke) for projections")
    a = ap.parse_args()
    if a.cmd == "render":
        return cmd_render(a)
    try:
        return asyncio.run({"smoke": cmd_smoke, "reconstruct": cmd_reconstruct, "guesses": cmd_guesses}[a.cmd](a))
    except ModelError as e:
        print(f"[error] {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
