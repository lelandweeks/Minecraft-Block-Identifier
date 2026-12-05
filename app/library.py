"""Corrections library (PR #12): the blocks the builder confirmed in saved projects, for use in their other builds.

Only with the sharing switch on ("Share my corrections across my builds", off by default): "Save project" puts the
project's confirmed blocks (marker picks and 3D part picks) here, replacing that project's earlier entries. A new
project (switch on) gets the entries of OTHER projects as examples, after its own confirmed blocks and under the same
similarity gate (app/memory.py), marked "confirmed in another build". Nothing leaves the machine:

    samples/library/index.json        [{id, block_id, source (project name), added_at}]
    samples/library/<id>.png          the crop as the model sees it (cut from the saved screenshot, with that
                                      screenshot's lighting correction: the same cut as a project's own memory)

samples/ is git-ignored. No model calls.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

from PIL import Image

from app import assets, light, memory
from app.config import REPO_ROOT

LIB_DIR = Path(os.environ.get("LIBRARY_DIR") or REPO_ROOT / "samples" / "library")   # tests point it elsewhere
MAX_ENTRIES = 2000


def _index() -> list[dict]:
    p = LIB_DIR / "index.json"
    return json.loads(p.read_text()) if p.is_file() else []


def _write(entries: list[dict]) -> None:
    LIB_DIR.mkdir(parents=True, exist_ok=True)
    tmp = LIB_DIR / "index.json.tmp"
    tmp.write_text(json.dumps(entries, indent=1))
    tmp.replace(LIB_DIR / "index.json")


def entries() -> list[dict]:
    return _index()


def crop_path(entry_id: str) -> Path:
    if not entry_id.isalnum() or not any(e["id"] == entry_id for e in _index()):
        raise ValueError("No such library entry.")
    return LIB_DIR / f"{entry_id}.png"


def add_project(name: str, project: dict, shot_file) -> dict:
    """Replace `name`'s entries with the confirmed blocks of the saved project. shot_file(key) -> the screenshot's path.
    Each confirmation needs a block ID, its screenshot key and its box (crops are cut from the saved screenshot)."""
    keep = [e for e in _index() if e["source"] != name]
    for e in _index():
        if e["source"] == name:
            (LIB_DIR / f"{e['id']}.png").unlink(missing_ok=True)
    corr = {s.get("key"): s.get("correction") for s in project.get("screenshots", [])}
    imgs: dict[str, Image.Image] = {}
    added = []
    LIB_DIR.mkdir(parents=True, exist_ok=True)
    for c in project.get("confirmations", []):
        bid = str(c.get("block_id", "")).removeprefix("minecraft:")
        key, box = str(c.get("shot", "")), c.get("box")
        if not assets.is_valid(bid) or not box or len(box) != 4:
            continue
        try:
            if key not in imgs:
                imgs[key] = Image.open(shot_file(key)).convert("RGB")
        except (ValueError, OSError):
            continue
        img = imgs[key]
        cr = light.Correction.from_json(corr.get(key) or None)
        if not cr.calibrated_with:
            cr = light.Correction(light.exposure_gain(img))   # what the server uses for this screenshot
        b = [max(0, box[0]), max(0, box[1]), min(img.width, box[2]), min(img.height, box[3])]
        if b[2] - b[0] < 4 or b[3] - b[1] < 4:
            continue
        crop = cr.apply(img).crop(tuple(int(round(v)) for v in b))
        eid = uuid.uuid4().hex[:16]
        crop.save(LIB_DIR / f"{eid}.png")
        added.append({"id": eid, "block_id": bid, "source": name, "added_at": time.strftime("%Y-%m-%d %H:%M:%S")})
    _write((keep + added)[-MAX_ENTRIES:])
    return {"added": len(added), "total": len(keep) + len(added)}


def delete(entry_id: str) -> int:
    es = _index()
    left = [e for e in es if e["id"] != entry_id]
    if len(left) == len(es):
        raise ValueError("No such library entry.")
    (LIB_DIR / f"{entry_id}.png").unlink(missing_ok=True)
    _write(left)
    return len(left)


def delete_all() -> int:
    n = 0
    for e in _index():
        (LIB_DIR / f"{e['id']}.png").unlink(missing_ok=True)
        n += 1
    _write([])
    return n


_loaded: dict[str, memory.Confirmed] = {}   # entry id -> its Confirmed (crop and colour feature computed once)


def confirmed(exclude_source: str = "") -> list[memory.Confirmed]:
    """The library as memory: every entry not from `exclude_source` (the open project's own name)."""
    out = []
    for e in _index():
        if e["source"] == exclude_source:
            continue
        if e["id"] not in _loaded:
            p = LIB_DIR / f"{e['id']}.png"
            if not p.is_file():
                continue
            _loaded[e["id"]] = memory.Confirmed(e["block_id"], Image.open(p).convert("RGB"), f"library:{e['source']}",
                                                other_build=True)
        out.append(_loaded[e["id"]])
    return out
