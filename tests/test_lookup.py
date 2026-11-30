import numpy as np
from PIL import Image

from app import assets, lookup


def test_index_covers_every_valid_block_and_lists_exclusions():
    rep = lookup.texture_report()
    assert rep["indexed"] == len(assets.block_ids()) == 1213
    assert "lava" in rep["excluded_not_a_valid_block_id"]
    assert "water" in rep["excluded_not_a_valid_block_id"]
    assert rep["indexed"] + len(rep["excluded_not_a_valid_block_id"]) == rep["texture_files"]


def test_animation_strip_vs_non_square_texture():
    _, strip = lookup.load_texture("magma_block")
    assert strip["animation_frames"] > 1
    arr, chest = lookup.load_texture("chest")  # 14x15: taller than wide, but not an animation strip
    assert "animation_frames" not in chest and chest["resized_from"] == [14, 15]
    assert arr.shape == (16, 16, 4)


def test_grayscale_tinted_texture_gets_tint():
    arr, notes = lookup.load_texture("redstone_wire")
    assert notes["grayscale"] and notes["tint_applied"]
    opaque = arr[arr[..., 3] > 0][:, :3]
    assert opaque[:, 0].max() > 0 and opaque[:, 1].max() == 0


def test_tie_order_prefers_full_blocks():
    assert sorted(["oak_sign", "oak_stairs", "oak_planks"], key=lookup.tie_order)[0] == "oak_planks"
    assert sorted(["infested_stone", "stone_slab", "stone"], key=lookup.tie_order)[0] == "stone"


def _texture_crop(block_id: str, brightness: float = 1.0) -> Image.Image:
    arr, _ = lookup.load_texture(block_id)
    rgb = np.clip(arr[..., :3] * brightness, 0, 255).astype(np.uint8)
    return Image.fromarray(rgb, "RGB").resize((134, 134), Image.NEAREST)


def test_texture_finds_itself():
    for bid in ("stone", "oak_planks", "bricks", "red_wool", "diamond_ore"):
        top = [b for b, _ in lookup.lookup(_texture_crop(bid), k=1)]
        assert top == [bid], (bid, top)


def test_darkened_texture_stays_near_the_top():
    # In-game faces are darker than the flat texture; the brightness match should absorb it.
    for bid in ("stone", "oak_planks", "bricks", "red_wool", "diamond_ore"):
        top = [b for b, _ in lookup.lookup(_texture_crop(bid, 0.75), k=3)]
        assert bid in top, (bid, top)


def test_features_are_cached_on_disk():
    lookup.index()
    assert (lookup.settings.cache_dir / "texture_features.npz").is_file()

