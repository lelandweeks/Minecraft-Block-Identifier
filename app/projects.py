"""Saved projects (the "Save project" / "Open project" buttons). A project = one build: its screenshots, their
markers, and the blocks the builder confirmed (block ID, crop, which screenshot). It lives in the open page; it is
written to disk only when the user clicks "Save project", as

    samples/projects/<name>/project.json     markers, confirmations (crops as PNG data URLs), screenshot list
    samples/projects/<name>/<key>.png|jpg    the screenshots

samples/ is git-ignored, so nothing here can be committed. No model calls.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from app.config import REPO_ROOT

PROJECTS_DIR = Path(os.environ.get("PROJECTS_DIR") or REPO_ROOT / "samples" / "projects")   # tests point it elsewhere
NAME_RE = re.compile(r"[A-Za-z0-9_\-]{1,60}")
KEY_RE = re.compile(r"[A-Za-z0-9]{1,32}")
EXTS = {"image/png": ".png", "image/jpeg": ".jpg", "image/jpg": ".jpg"}


def safe_name(raw: str) -> str:
    name = re.sub(r"[^A-Za-z0-9_\-]+", "_", str(raw)).strip("_")[:60]
    if not NAME_RE.fullmatch(name or ""):
        raise ValueError("Give the project a name (letters, digits, _ and -).")
    return name


def project_dir(name: str) -> Path:
    if not NAME_RE.fullmatch(name):
        raise ValueError("Unknown project name.")
    return PROJECTS_DIR / name


def save(name: str, project: dict, shots: list[tuple[str, str, bytes]]) -> dict:
    """project = the page's JSON (screenshots listed by key); shots = [(key, content type, bytes)] for the
    screenshots whose bytes are sent (one already on disk under its key need not be sent again)."""
    d = project_dir(safe_name(name))
    d.mkdir(parents=True, exist_ok=True)
    for key, ctype, data in shots:
        if not KEY_RE.fullmatch(key) or ctype not in EXTS:
            raise ValueError(f"Bad screenshot {key!r}.")
        for old in d.glob(f"{key}.*"):
            old.unlink()
        (d / f"{key}{EXTS[ctype]}").write_bytes(data)
    keys = [s.get("key") for s in project.get("screenshots", [])]
    for k in keys:
        if not KEY_RE.fullmatch(str(k)) or not any(d.glob(f"{k}.*")):
            raise ValueError(f"Screenshot {k!r} is missing from the save.")
    for f in d.iterdir():   # screenshots removed from the project
        if f.suffix in (".png", ".jpg") and f.stem not in keys:
            f.unlink()
    project = {**project, "name": d.name, "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    (d / "project.json").write_text(json.dumps(project))
    path = d.relative_to(REPO_ROOT) if d.is_relative_to(REPO_ROOT) else d
    return {"name": d.name, "path": str(path), "screenshots": len(keys),
            "confirmed": len(project.get("confirmations", []))}


def list_all() -> list[dict]:
    out = []
    for p in sorted(PROJECTS_DIR.glob("*/project.json")):
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        out.append({"name": p.parent.name, "saved_at": d.get("saved_at", ""),
                    "screenshots": len(d.get("screenshots", [])), "confirmed": len(d.get("confirmations", []))})
    out.sort(key=lambda x: x["saved_at"], reverse=True)
    return out


def load(name: str) -> dict:
    p = project_dir(name) / "project.json"
    if not p.is_file():
        raise ValueError("No saved project by that name.")
    return json.loads(p.read_text())


def shot_path(name: str, key: str) -> Path:
    if not KEY_RE.fullmatch(key):
        raise ValueError("Bad screenshot key.")
    hits = sorted(project_dir(name).glob(f"{key}.*"))
    if not hits:
        raise ValueError("Screenshot not found.")
    return hits[0]
