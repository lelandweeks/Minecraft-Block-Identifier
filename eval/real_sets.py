"""Development and held-out real-build boxes (PR #5).

Development set: the 27 boxes labelled on these 4 Crimson Hearth screenshots before PR #5 started. Every choice and
every threshold in PR #5 is made on them only.
Held-out set: every box on any OTHER screenshot labelled on the /score page (samples/fixture_real_*.json). They are
scored only by `python -m eval.run_real --set heldout`, for the old and the new default, once, after all choices.
A box added later to a development screenshot is in neither set (counted, never scored).
"""
from __future__ import annotations

from app import realfix
from app.config import REPO_ROOT

DEV_FIXTURES = ("Screenshot_2026-11-02_at_9_13_28_AM", "Screenshot_2026-11-02_at_9_13_36_AM",
                "Screenshot_2026-11-02_at_9_13_43_AM", "Screenshot_2026-11-02_at_9_14_07_AM")
DEV_N = 27
# (fixture, box id) of the 27 development boxes, frozen at the start of PR #5.
DEV_IDS = {(DEV_FIXTURES[0], i) for i in range(1, 12)} | {(DEV_FIXTURES[1], i) for i in range(1, 4)} \
    | {(DEV_FIXTURES[2], i) for i in range(1, 8)} | {(DEV_FIXTURES[3], i) for i in range(1, 7)}


def all_boxes() -> list[dict]:
    out = []
    for fx in realfix.load_all():
        for b in fx["boxes"]:
            out.append({"fixture": fx["name"], "screenshot": str(REPO_ROOT / fx["screenshot"]), "id": b["id"],
                        "box": b["box"], "truth": b["block_id"], "material": b["material"], "shape": b["shape"]})
    return out


def dev_boxes() -> list[dict]:
    out = [t for t in all_boxes() if (t["fixture"], t["id"]) in DEV_IDS]
    if len(out) != DEV_N:
        raise SystemExit(f"Expected {DEV_N} development boxes, found {len(out)}: a development fixture changed.")
    return out


def heldout_boxes() -> list[dict]:
    return [t for t in all_boxes() if t["fixture"] not in DEV_FIXTURES]


def unused_count() -> int:
    """Boxes added to a development screenshot after PR #5 started: in neither set."""
    return sum(1 for t in all_boxes() if t["fixture"] in DEV_FIXTURES and (t["fixture"], t["id"]) not in DEV_IDS)
