"""Lighting correction for a whole screenshot. No API calls.

Auto-exposure: ONE gain for the whole screenshot (never per crop), chosen so that the screenshot's bright end
(the PERCENTILE-th percentile of pixel luminance) reaches TARGET, the bright end of a daylight screenshot. The
gain only brightens (>= 1) and is capped at GAIN_MAX. TARGET and PERCENTILE were tuned on fixture 01 and the
plain shape wall only in PR #4 (eval/light_eval.py; removed in the cleanup, see git tag pre-cleanup).

Calibration (optional): the user marks one block and names it. From that block's pixels (foreground mask,
after auto-exposure) and the block's flat face texture, one factor per colour channel is computed:
    factor_c = texture mean_c / observed block mean_c
and reused for every later box of the same screenshot. It corrects the colour cast of moonlight or a shader as
well as the brightness.

Correction of a pixel: clip(pixel * gain * factor_c, 0, 255). Because it is a per-pixel multiply, applying it to
a region cut from the screenshot is the same as applying it to the screenshot and cutting the region.

Too dark: a box whose block pixels still average below DARK_LUMA after correction is flagged unsure.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from PIL import Image

LUMA = np.array([0.2126, 0.7152, 0.0722])
PERCENTILE = 99.0
TARGET = 240.0      # tuned on fixture 01 + the plain wall (PR #4)
GAIN_MAX = 4.0
DARK_LUMA = 21.0    # largest whole number that flags no fixture-01 box (PR #4)
FACTOR_RANGE = (0.25, 4.0)   # a calibration factor outside this is refused as implausible


@dataclass
class Correction:
    gain: float = 1.0
    factors: list[float] = field(default_factory=lambda: [1.0, 1.0, 1.0])
    calibrated_with: str | None = None

    @property
    def per_channel(self) -> np.ndarray:
        return self.gain * np.asarray(self.factors, dtype=np.float64)

    @property
    def identity(self) -> bool:
        return bool(np.allclose(self.per_channel, 1.0))

    def apply(self, img: Image.Image) -> Image.Image:
        img = img.convert("RGB")
        if self.identity:
            return img
        a = np.asarray(img, dtype=np.float64) * self.per_channel
        return Image.fromarray(np.clip(np.rint(a), 0, 255).astype(np.uint8), "RGB")

    def to_json(self) -> dict:
        return {"gain": round(self.gain, 4), "factors": [round(f, 4) for f in self.factors],
                "calibrated_with": self.calibrated_with}

    @classmethod
    def from_json(cls, d: dict | None) -> "Correction":
        if not d:
            return cls()
        g = float(d.get("gain", 1.0))
        f = [float(x) for x in (d.get("factors") or [1.0, 1.0, 1.0])]
        if not (1.0 <= g <= GAIN_MAX) or len(f) != 3 or not all(FACTOR_RANGE[0] <= x <= FACTOR_RANGE[1] for x in f):
            raise ValueError("correction out of range")
        return cls(g, f, d.get("calibrated_with"))


def bright_end(img: Image.Image, percentile: float = PERCENTILE) -> float:
    a = np.asarray(img.convert("RGB"), dtype=np.float64)
    if a.shape[0] * a.shape[1] > 2_000_000:          # subsample very large screenshots (same percentile)
        step = int(np.ceil(np.sqrt(a.shape[0] * a.shape[1] / 2_000_000)))
        a = a[::step, ::step]
    return float(np.percentile(a.reshape(-1, 3) @ LUMA, percentile))


def exposure_gain(img: Image.Image, target: float | None = None, percentile: float | None = None) -> float:
    """The one gain for the whole screenshot."""
    b = bright_end(img, PERCENTILE if percentile is None else percentile)
    t = TARGET if target is None else target
    return float(np.clip(t / max(b, 1.0), 1.0, GAIN_MAX))


def block_luma(m) -> float:
    """Mean luminance of a mask's block pixels (app/mask.py Mask)."""
    return float((m.rgb[m.block] @ LUMA).mean()) if m.block.any() else 0.0


def calibrate(corrected_crop: Image.Image, reference_rgb: np.ndarray) -> list[float]:
    """Per-channel factors that map the block pixels of `corrected_crop` (already auto-exposed) onto the mean colour
    of `reference_rgb` ((P, 3) opaque pixels of the true block's face texture)."""
    from app import mask as fgmask
    m = fgmask.foreground(corrected_crop)
    px = m.rgb[m.block].reshape(-1, 3)
    px = px[(px < 250).all(1)] if (px < 250).all(1).sum() >= 16 else px   # clipped pixels say nothing
    obs = np.maximum(px.mean(0), 1.0)
    f = np.asarray(reference_rgb, dtype=np.float64).mean(0) / obs
    if not all(FACTOR_RANGE[0] <= x <= FACTOR_RANGE[1] for x in f):
        raise ValueError(f"calibration factors {np.round(f, 2).tolist()} are implausible (allowed "
                         f"{FACTOR_RANGE[0]}-{FACTOR_RANGE[1]}); is the box on the named block?")
    return [float(x) for x in f]


def reference_rgb(block_id: str) -> np.ndarray:
    """(P, 3) opaque pixels of a block's stored face texture (the side face for most blocks)."""
    from app import matlookup
    faces = matlookup._blocks_json().get(block_id)
    if not faces:
        raise ValueError(f"unknown block {block_id!r}")
    f = next((f for f in faces if f["selected"]), faces[0])
    arr = matlookup._load_face(matlookup.settings.face_textures_dir / f["textureFile"])
    px = arr[..., :3][arr[..., 3] > 127]
    if not len(px):
        raise ValueError(f"{block_id} has no opaque face pixels to calibrate against")
    return px


def calibration(img: Image.Image, box: list[float], block_id: str, gain: float | None = None) -> Correction:
    """Correction for the whole screenshot `img` from one marked block: auto-exposure gain (computed from `img`
    unless given) plus per-channel factors from the box."""
    g = exposure_gain(img) if gain is None else gain
    exposed = Correction(g).apply(img.crop(tuple(int(round(v)) for v in box)))
    return Correction(g, calibrate(exposed, reference_rgb(block_id)), block_id)
