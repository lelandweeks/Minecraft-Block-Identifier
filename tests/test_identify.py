import asyncio

import numpy as np
from PIL import Image

from app import lookup
from app.verify import crop_box, identify_crop, upscale_small


def _stone_crop(side: int) -> Image.Image:
    arr, _ = lookup.load_texture("stone")
    return Image.fromarray(arr[..., :3].astype(np.uint8), "RGB").resize((side, side), Image.NEAREST)


def test_lookup_only_identify_needs_no_client():
    result, cost = asyncio.run(identify_crop(None, _stone_crop(64), method="D"))
    assert cost == 0.0 and result["method"] == "D"
    assert result["top3"][0]["block_id"] == "stone" and result["top3"][0]["confidence"] is None
    assert len(result["lookup_top"]) == 10 and all(isinstance(g["block_id"], str) for g in result["lookup_top"])


def test_crop_helpers():
    img = _stone_crop(200)
    assert crop_box(img, [0.0, 0.0, 0.5, 0.25]).size == (100, 50)
    assert upscale_small(Image.new("RGB", (32, 64))).size == (128, 256)
    assert upscale_small(Image.new("RGB", (200, 150))).size == (200, 150)
