import numpy as np
import pytest
from PIL import Image

from app import light
from tests.test_matlookup import _face


def _shot(level: float, cast=(1.0, 1.0, 1.0)) -> Image.Image:
    rng = np.random.default_rng(0)
    a = rng.uniform(0, 255, (60, 80, 3)) * level * np.array(cast)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def test_gain_only_brightens_and_is_capped():
    bright = Image.new("RGB", (40, 40), (250, 250, 250))
    assert light.exposure_gain(bright) == 1.0                   # bright end already above the target
    g = light.exposure_gain(_shot(0.35))
    assert 1.0 < g < light.GAIN_MAX
    assert light.exposure_gain(_shot(0.01)) == light.GAIN_MAX


def test_one_gain_for_the_whole_image_equals_correcting_any_crop():
    img = _shot(0.3)
    c = light.Correction(light.exposure_gain(img), [1.1, 1.0, 0.8])
    box = (10, 5, 50, 40)
    assert np.array_equal(np.asarray(c.apply(img).crop(box)), np.asarray(c.apply(img.crop(box))))


def test_calibration_removes_a_colour_cast():
    # A tuff-bricks face under a dim blue light: after calibration its mean matches the flat texture.
    tex = _face("tuff_bricks")
    cast = np.array([0.4, 0.4, 0.7])
    shot = Image.fromarray(np.clip(tex * cast, 0, 255).astype(np.uint8)).resize((96, 96), Image.NEAREST)
    corr = light.calibration(shot, [0, 0, 96, 96], "tuff_bricks", gain=1.0)
    fixed = np.asarray(corr.apply(shot), dtype=float).reshape(-1, 3).mean(0)
    assert np.allclose(fixed, tex.reshape(-1, 3).mean(0), rtol=0.06)
    assert corr.factors[2] < corr.factors[0]                   # blue is turned down relative to red


def test_correction_json_is_validated():
    assert light.Correction.from_json({"gain": 2.0, "factors": [1.2, 1.2, 0.7]}).gain == 2.0
    for bad in ({"gain": 0.5}, {"gain": 9}, {"gain": 1, "factors": [1, 1]}, {"gain": 1, "factors": [10, 1, 1]}):
        with pytest.raises(ValueError):
            light.Correction.from_json(bad)
