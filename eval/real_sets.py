"""Development and held-out real-build boxes (PR #5).

Development set: the 27 boxes labelled on these 4 Crimson Hearth screenshots before PR #5 started. Every choice and
every threshold in PR #5 is made on them only.
Held-out set: every box on the other 3 Crimson Hearth screenshots (31 boxes), which were all the other labelled
screenshots when PR #5 froze the set. They were scored by `python -m eval.run_real --set heldout`, for the old and the
new default, once, after all choices. (Until the cleanup this read "any other screenshot", which after PR #9 also took
in the second build's 41 boxes; it is now pinned to the 31.)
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


HELDOUT_N = 31


def heldout_boxes() -> list[dict]:
    out = [t for t in crimson_boxes() if t["fixture"] not in DEV_FIXTURES]
    if len(out) != HELDOUT_N:
        raise SystemExit(f"Expected {HELDOUT_N} PR #5 held-out boxes, found {len(out)}: a Crimson Hearth fixture changed.")
    return out


def unused_count() -> int:
    """Boxes added to a development screenshot after PR #5 started: in neither set."""
    return sum(1 for t in all_boxes() if t["fixture"] in DEV_FIXTURES and (t["fixture"], t["id"]) not in DEV_IDS)


# ---------- PR #9 (memory and evals) ----------
# Development: all 58 boxes on the 7 Crimson Hearth screenshots (PR #5's development and held-out sets together, both
# used before). Every design and tuning choice of PR #9 is made on these only. Read by name, so no other label file is
# opened while developing.
CRIMSON_FIXTURES = ("Screenshot_2026-11-02_at_9_13_28_AM", "Screenshot_2026-11-02_at_9_13_36_AM",
                    "Screenshot_2026-11-02_at_9_13_43_AM", "Screenshot_2026-11-02_at_9_13_51_AM",
                    "Screenshot_2026-11-02_at_9_13_59_AM", "Screenshot_2026-11-02_at_9_14_07_AM",
                    "Screenshot_2026-11-02_at_9_14_13_AM")
CRIMSON_N = 58


def _boxes_of(name: str) -> list[dict]:
    import json
    d = json.loads((realfix.fixture_path(name)).read_text())
    return [{"fixture": name, "screenshot": str(REPO_ROOT / d["screenshot"]), "id": b["id"], "box": b["box"],
             "truth": b["block_id"], "material": b["material"], "shape": b["shape"]} for b in d["boxes"]]


def crimson_boxes() -> list[dict]:
    out = [t for f in CRIMSON_FIXTURES for t in _boxes_of(f)]
    if len(out) != CRIMSON_N:
        raise SystemExit(f"Expected {CRIMSON_N} Crimson Hearth boxes, found {len(out)}: a development fixture changed.")
    return out


# Held-out for PR #9: the second build (a cherry blossom house), frozen when the user said labelling was finished,
# before any model call on it: 41 boxes on these 5 screenshots.
BUILD2_FIXTURES = ("Screenshot_2026-12-04_at_7_39_35_PM", "Screenshot_2026-12-04_at_7_39_44_PM",
                   "Screenshot_2026-12-04_at_7_39_53_PM", "Screenshot_2026-12-04_at_7_40_02_PM",
                   "Screenshot_2026-12-04_at_7_40_12_PM")
BUILD2_N = 41


def build2_boxes() -> list[dict]:
    """Held-out for PR #9 (item 7 only)."""
    out = [t for f in BUILD2_FIXTURES for t in _boxes_of(f)]
    if len(out) != BUILD2_N:
        raise SystemExit(f"Expected {BUILD2_N} held-out boxes, found {len(out)}: a held-out fixture changed.")
    return out
