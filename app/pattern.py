"""Pattern match: normalised cross-correlation (NCC) of a crop against 16x16 textures, over shifts (and, when a
bank is built with dihedral=True, the 4 rotations and their mirror images; the app's lookup has them off since
PR #4). No API calls.

Why NCC on luminance: in-game faces are the flat texture times a shading factor (and a shader may add
an offset), so a zero-mean, unit-variance comparison of brightness is unaffected by either. Colour is
scored separately (app/lookup.py hist distance).

Geometry: the crop is resized to a (16*sub) square, so one texel = `sub` pixels. A margin of `margin`
texels on every side is masked out (it often holds the neighbouring block or sky). Textures tile in the
world, so shifts wrap around; a shift is allowed up to `max_shift` texels in each direction, in steps of
1/sub texel. All shifts are scored at once with FFTs.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

SIZE = 16
LUMA = np.array([0.2126, 0.7152, 0.0722])
RESIZE = {"box": Image.BOX, "bilinear": Image.BILINEAR, "nearest": Image.NEAREST, "lanczos": Image.LANCZOS}

# The 8 symmetries of a square: k quarter turns, then optional left-right mirror.
DIHEDRAL = [(k, m) for m in (False, True) for k in range(4)]
DIHEDRAL_NAMES = [f"rot{90 * k}" + ("+mirror" if m else "") for k, m in DIHEDRAL]


def luminance(rgba: np.ndarray, background: float = 128.0) -> np.ndarray:
    """(..., 16, 16, 4) RGBA 0-255 -> (..., 16, 16) luminance, transparent pixels over grey."""
    a = rgba[..., 3:4] / 255.0
    rgb = rgba[..., :3] * a + background * (1 - a)
    return rgb @ LUMA


def _transform(x: np.ndarray, k: int, mirror: bool) -> np.ndarray:
    y = np.rot90(x, k, axes=(-2, -1))
    return y[..., ::-1] if mirror else y


@dataclass
class TextureBank:
    """FFTs of upsampled texture luminance (and its square) for every texture x symmetry."""
    sub: int
    n: int
    dihedral: list[tuple[int, bool]]
    ft: np.ndarray    # (n, D, L, L//2+1) complex
    ft2: np.ndarray   # same, of t^2

    @property
    def L(self) -> int:
        return SIZE * self.sub


def build_bank(lum: np.ndarray, sub: int = 4, dihedral: bool = True) -> TextureBank:
    """lum: (n, 16, 16) texture luminance."""
    syms = DIHEDRAL if dihedral else DIHEDRAL[:1]
    stack = np.stack([_transform(lum, k, m) for k, m in syms], axis=1)       # (n, D, 16, 16)
    up = np.repeat(np.repeat(stack, sub, axis=-2), sub, axis=-1).astype(np.float32)
    return TextureBank(sub, lum.shape[0], syms, np.fft.rfft2(up).astype(np.complex64),
                       np.fft.rfft2(up * up).astype(np.complex64))


def query_lum(crop: Image.Image, sub: int = 4, resize: str = "box") -> np.ndarray:
    L = SIZE * sub
    small = crop.convert("RGB").resize((L, L), RESIZE[resize])
    return np.asarray(small, dtype=np.float32) @ LUMA.astype(np.float32)


def _shift_mask(L: int, sub: int, max_shift: float) -> np.ndarray:
    s = np.arange(L)
    signed = np.where(s > L // 2, s - L, s)
    ok = np.abs(signed) <= max_shift * sub + 1e-9
    return ok[:, None] & ok[None, :]


@dataclass
class PatternResult:
    score: np.ndarray      # (n,) best NCC in [-1, 1], higher = more alike
    sym: np.ndarray        # (n,) index into bank.dihedral of the best symmetry
    shift: np.ndarray      # (n, 2) best (dy, dx) in texels


def window(L: int, sub: int, margin: float) -> np.ndarray:
    """(L, L) bool: the square inside a margin of `margin` texels."""
    m = np.zeros((L, L), bool)
    k = int(round(margin * sub))
    m[k:L - k, k:L - k] = True
    return m


def match(q: np.ndarray, bank: TextureBank, margin: float = 1.0, max_shift: float = 2.0,
          chunk: int = 256, mask: np.ndarray | None = None) -> PatternResult:
    """NCC of query luminance q (L, L) against every texture in the bank. Only pixels inside the margin window are
    compared, or, when `mask` (L, L bool) is given, only the pixels it marks (the block pixels of a masked box)."""
    L, sub = bank.L, bank.sub
    m = (window(L, sub, margin) if mask is None else mask).astype(np.float32)
    n_px = m.sum()
    qz = (q - (q * m).sum() / n_px) * m
    q_energy = float((qz * qz).sum())
    if q_energy < 1e-6:   # flat crop: no pattern to compare
        return PatternResult(np.zeros(bank.n), np.zeros(bank.n, int), np.zeros((bank.n, 2)))
    fq = np.conj(np.fft.rfft2(qz)).astype(np.complex64)
    fm = np.conj(np.fft.rfft2(m)).astype(np.complex64)
    allowed = _shift_mask(L, sub, max_shift)
    best = np.full(bank.n, -np.inf)
    best_sym = np.zeros(bank.n, int)
    best_shift = np.zeros((bank.n, 2))
    for a in range(0, bank.n, chunk):
        ft, ft2 = bank.ft[a:a + chunk], bank.ft2[a:a + chunk]
        c = np.fft.irfft2(ft * fq, s=(L, L))                   # sum_p qz[p] t[p+s]
        s1 = np.fft.irfft2(ft * fm, s=(L, L))                  # sum_p m[p] t[p+s]
        s2 = np.fft.irfft2(ft2 * fm, s=(L, L))
        var = np.maximum(s2 - s1 * s1 / n_px, 1e-3)
        ncc = c / np.sqrt(q_energy * var)
        ncc = np.where(allowed, ncc, -np.inf)
        flat = ncc.reshape(ncc.shape[0], -1)                    # (chunk, D*L*L)
        idx = flat.argmax(1)
        d, rest = np.divmod(idx, L * L)
        dy, dx = np.divmod(rest, L)
        best[a:a + chunk] = flat[np.arange(len(idx)), idx]
        best_sym[a:a + chunk] = d
        sy = np.where(dy > L // 2, dy - L, dy) / sub
        sx = np.where(dx > L // 2, dx - L, dx) / sub
        best_shift[a:a + chunk] = np.c_[sy, sx]
    return PatternResult(best, best_sym, best_shift)
