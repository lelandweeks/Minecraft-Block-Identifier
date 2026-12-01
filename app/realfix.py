"""Real-build scored fixtures (/score page). The user uploads any screenshot, drags a box on a block and names its
true block ID; each fixture is samples/fixture_real_<name>.json (samples/ is git-ignored, like the screenshot).
No model calls while labelling. Scored by `python -m eval.run_real`.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from app import assets, shapes
from app.config import REPO_ROOT

SAMPLES_DIR = REPO_ROOT / "samples"
PREFIX = "fixture_real_"


def safe_name(filename: str) -> str:
    stem = Path(filename).stem
    name = re.sub(r"[^A-Za-z0-9_\-]+", "_", stem).strip("_")[:60]
    if not name:
        raise ValueError("The file name gives no usable fixture name.")
    return name


def fixture_path(name: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,60}", name):
        raise ValueError("Fixture name may only use letters, digits, _ and - (max 60).")
    return SAMPLES_DIR / f"{PREFIX}{name}.json"


def store_screenshot(data: bytes, filename: str, size: tuple[int, int]) -> dict:
    """Save the screenshot as samples/real_<name><ext>. A different picture with the same name gets a hash suffix,
    so labels never point at the wrong image."""
    SAMPLES_DIR.mkdir(exist_ok=True)
    name = safe_name(filename)
    ext = Path(filename).suffix.lower() if Path(filename).suffix.lower() in (".png", ".jpg", ".jpeg") else ".png"
    digest = hashlib.sha256(data).hexdigest()
    shot = SAMPLES_DIR / f"real_{name}{ext}"
    if shot.is_file() and hashlib.sha256(shot.read_bytes()).hexdigest() != digest:
        name = f"{name}_{digest[:8]}"
        shot = SAMPLES_DIR / f"real_{name}{ext}"
    if not shot.is_file():
        shot.write_bytes(data)
    fx = fixture_path(name)
    boxes = json.loads(fx.read_text())["boxes"] if fx.is_file() else []
    return {"name": name, "screenshot": str(shot.relative_to(REPO_ROOT)), "image_size": list(size), "boxes": boxes}


def save(payload: dict) -> dict:
    name = str(payload.get("name", ""))
    out = fixture_path(name)
    shot = str(payload.get("screenshot", ""))
    if not shot.startswith("samples/real_") or not (REPO_ROOT / shot).is_file():
        raise ValueError("Upload the screenshot first.")
    w, h = (int(v) for v in payload["image_size"])
    boxes = []
    for i, b in enumerate(payload.get("boxes") or []):
        bid = str(b.get("block_id", "")).strip().removeprefix("minecraft:")
        if not assets.is_valid(bid):
            raise ValueError(f"Box {i + 1}: unknown block ID {bid!r}.")
        x0, y0, x1, y1 = (int(round(float(v))) for v in b["box"])
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
        if x1 - x0 < 4 or y1 - y0 < 4:
            raise ValueError(f"Box {i + 1} is smaller than 4 pixels.")
        boxes.append({"id": int(b.get("id", i + 1)), "box": [x0, y0, x1, y1], "block_id": bid,
                      "material": shapes.material_of(bid), "shape": shapes.shape_of(bid)})
    out.write_text(json.dumps({"kind": "real_build", "screenshot": shot, "image_size": [w, h], "boxes": boxes},
                              indent=1) + "\n")
    return {"path": str(out.relative_to(REPO_ROOT)), "n_boxes": len(boxes)}


def load_all() -> list[dict]:
    """Every saved real-build fixture: [{"name", "screenshot", "boxes"}]."""
    out = []
    for p in sorted(SAMPLES_DIR.glob(f"{PREFIX}*.json")):
        d = json.loads(p.read_text())
        if d.get("kind") == "real_build" and d.get("boxes"):
            out.append({"name": p.stem.removeprefix(PREFIX), **d})
    return out
