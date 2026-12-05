"""Demo mode (APP_DEMO=1): a scripted walk through a build that answers at once from the disk cache.

The script is samples/demo_script.json (git-ignored, like every screenshot): an ordered list of steps, each
{"screenshot": "samples/<file>.png", "box": [x0, y0, x1, y1], "correction": "<block ID>" (optional), "note": "..."}.
A step's "correction" is the block the presenter picks for that box (a correction, or a confirmation when it equals
the model's answer); it becomes a confirmed block for every later step.

`python -m app.demo_warm` runs the script through the app's own pipeline (app/main.py app_identify), so every step's
requests are in cache/responses. With APP_DEMO=1 the page snaps a box that overlaps the next scripted box on the same
screenshot to that box, so its request is the warmed one and returns at once. A box that matches no step runs live.
The warmed memory for step i is the corrections of steps before i; if the presenter picks other blocks during the
demo, later steps no longer match the cache and run live (correctly, just not instantly).

3D model (PR #11): with APP_DEMO=1, "Build model" on a project that holds every screenshot of a saved build
(samples/model3d/<build>/model.json, made by `python -m eval.run_model3d`; the cherry blossom house and Crimson Hearth)
replays that saved result step by step with no model call (app/model3d/jobs.py replay_saved). Crimson Hearth's saved
build was made with IMG_0628, a screenshot sent by mistake (it is not the build); it is not needed for the match and is
shown nowhere.
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache

from app.config import REPO_ROOT

SCRIPT = REPO_ROOT / "samples" / "demo_script.json"
# Re-check (PR #12): the script's optional "recheck" step, {"project": "<saved project>", "part_corrections":
# [{"part": <index>, "block_id": "<block>"}], "marker_corrections": [{"marker": <id>, "block_id": "<block>"}],
# "note": "..."}. The presenter opens the project, makes those picks, and clicks "Re-check with my corrections";
# `python -m app.demo_warm --recheck` has put every re-check request in the cache (sharing switch off).


def load() -> list[dict]:
    if not SCRIPT.is_file():
        return []
    steps = json.loads(SCRIPT.read_text()).get("steps", [])
    for i, s in enumerate(steps):
        if not (REPO_ROOT / s["screenshot"]).is_file() or len(s.get("box", [])) != 4:
            raise ValueError(f"demo_script.json step {i + 1}: screenshot missing or box not [x0, y0, x1, y1].")
    return steps


@lru_cache(maxsize=64)
def screenshot_id(path: str) -> str:
    """The id /api/screenshot gives the same file (sha256 of its bytes, first 16 hex); the page's shot key is the same."""
    return hashlib.sha256((REPO_ROOT / path).read_bytes()).hexdigest()[:16]


def public_steps() -> list[dict]:
    """What the page needs to snap: each step's screenshot id and box (and its note)."""
    try:
        return [{"screenshot_id": screenshot_id(s["screenshot"]), "box": s["box"], "note": s.get("note", ""),
                 "correction": s.get("correction")} for s in load()]
    except (ValueError, OSError, KeyError) as e:
        return [{"error": str(e)}]


def recheck_step() -> dict | None:
    if not SCRIPT.is_file():
        return None
    r = json.loads(SCRIPT.read_text()).get("recheck")
    if not r:
        return None
    from app import projects
    if not (projects.project_dir(r["project"]) / "project.json").is_file():
        raise ValueError(f"demo_script.json recheck: no saved project {r['project']!r}.")
    return {"project": r["project"], "part_corrections": r.get("part_corrections", []),
            "marker_corrections": r.get("marker_corrections", []), "note": r.get("note", "")}


def public_recheck() -> dict | None:
    try:
        return recheck_step()
    except (ValueError, OSError, KeyError) as e:
        return {"error": str(e)}
