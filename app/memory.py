"""Project memory: learning from the blocks the builder confirmed in this build. No API calls here.

A confirmation = (block ID, the crop of the box, the screenshot it came from). When the project has confirmations,
identify_box (app/pipeline.py) shows the model up to N_EXAMPLES of them:
- chosen nearest the new box by colour (COLOUR FEATURE below), at most PER_ID per block ID;
- each as its crop (with its own screenshot's lighting correction) and its block ID, stated as "confirmed by the
  builder in this build";
- in both calls, after the box's own images, worded as evidence and never as a restriction (WORDING);
- the confirmed blocks' materials are added to call 2's options (nearest first, at most N_EXAMPLES new ones).
With no confirmations nothing is added, so the requests are byte-identical to the merged pipeline and cached
answers still apply.

nearest_block() is the no-model baseline: the block of the confirmed crop nearest by colour.

COLOUR FEATURE: the foreground pixels of the corrected crop (app/mask.py) in Lab: mean L, a, b and the standard
deviation of L (how much the texture's brightness varies). Euclidean distance. Set before any memory result was
seen; not tuned.
"""
from __future__ import annotations

import base64
import io
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from app import lookup, mask as fgmask, shapes

N_EXAMPLES = 6
PER_ID = 2
EXAMPLE_MIN, EXAMPLE_MAX = 128, 256   # side of each example crop as shown (nearest-neighbour upscale)

# Frozen after the development learning curve (eval/LEARNING.md, 58 Crimson Hearth boxes, one ordering): 6 examples
# with wording A, 6 with wording B and 3 with wording A got 63, 63 and 62 of 86 exact over k = 10 and 20; the rule
# (most exact, tie -> fewer examples, then A) kept 6 and A. Differences are within noise.
WORDING = {
    "A": {
        "head": ("Blocks the builder has already confirmed in this build, nearest in colour to the boxed block. "
                 "They are evidence, not a restriction: the boxed block may be a block that is not confirmed yet. "
                 "Each is a close-up from this build's screenshots:"),
        "item": "Confirmed by the builder in this build: {block_id}",
    },
    "B": {
        "head": ("Blocks the builder has already confirmed in this build, nearest in colour to the boxed block. "
                 "They are evidence, not a restriction: the boxed block may be a block that is not confirmed yet. "
                 "Use them to see how these blocks look in this build's lighting, and choose one only when its "
                 "texture and shape really match the boxed block; otherwise answer as if they were not here. "
                 "Each is a close-up from this build's screenshots:"),
        "item": "Confirmed by the builder in this build: {block_id}",
    },
}
DEFAULT_WORDING = "A"


@dataclass
class Confirmed:
    """One confirmed block: its ID and its crop, already lighting-corrected like its own screenshot."""
    block_id: str
    crop: Image.Image
    source: str = ""                 # the screenshot it came from (name or id); not sent to the model
    _feat: np.ndarray | None = field(default=None, repr=False)

    @property
    def feature(self) -> np.ndarray:
        if self._feat is None:
            self._feat = colour_feature(self.crop)
        return self._feat


def colour_feature(crop: Image.Image) -> np.ndarray:
    m = fgmask.foreground(crop)
    lab = lookup.srgb_to_lab(m.rgb)[m.block] if m.block.any() else lookup.srgb_to_lab(m.rgb).reshape(-1, 3)
    return np.array([*lab.mean(0), lab[:, 0].std()], dtype=np.float64)


def _ranked(memory: list[Confirmed], target: np.ndarray) -> list[tuple[float, Confirmed]]:
    out = [(float(np.linalg.norm(c.feature - target)), c) for c in memory]
    out.sort(key=lambda x: (x[0], x[1].block_id))
    return out


def choose_examples(memory: list[Confirmed], target: np.ndarray, n: int = N_EXAMPLES,
                    per_id: int = PER_ID) -> list[Confirmed]:
    """Up to n confirmations nearest the target by colour, at most per_id per block ID."""
    out: list[Confirmed] = []
    count: dict[str, int] = {}
    for _, c in _ranked(memory, target):
        if count.get(c.block_id, 0) >= per_id:
            continue
        out.append(c)
        count[c.block_id] = count.get(c.block_id, 0) + 1
        if len(out) >= n:
            break
    return out


def option_materials(memory: list[Confirmed], target: np.ndarray, n: int = N_EXAMPLES) -> list[str]:
    """The confirmed blocks' materials, nearest by colour first, de-duplicated, at most n."""
    out: list[str] = []
    for _, c in _ranked(memory, target):
        m = shapes.material_of(c.block_id) or c.block_id
        if m not in out:
            out.append(m)
        if len(out) >= n:
            break
    return out


def nearest_block(memory: list[Confirmed], target: np.ndarray) -> str | None:
    """No-model baseline: the block of the nearest confirmed crop."""
    r = _ranked(memory, target)
    return r[0][1].block_id if r else None


def content(examples: list[Confirmed], wording: str = DEFAULT_WORDING) -> list[dict]:
    """Content blocks for one call: the heading, then each example's line and picture."""
    from app.client import image_block
    from app.pipeline import _fit
    w = WORDING[wording]
    out: list[dict] = [{"type": "text", "text": w["head"]}]
    for c in examples:
        out += [{"type": "text", "text": w["item"].format(block_id=c.block_id)},
                image_block(_fit(c.crop.convert("RGB"), EXAMPLE_MIN, EXAMPLE_MAX))]
    return out


def decode_crop(data_url: str) -> Image.Image:
    """A crop sent by the page as a PNG data URL (or bare base64)."""
    raw = data_url.split(",", 1)[1] if data_url.startswith("data:") else data_url
    img = Image.open(io.BytesIO(base64.b64decode(raw)))
    img.load()
    return img.convert("RGB")
