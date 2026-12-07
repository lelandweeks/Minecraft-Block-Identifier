from app import assets, lookup


def test_index_covers_every_valid_block():
    idx = lookup.index()
    assert idx.n == len(assets.block_ids()) == 1213
    assert "lava" not in idx.ids and "water" not in idx.ids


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


def test_features_are_cached_on_disk():
    lookup.index()
    assert (lookup.settings.cache_dir / "texture_features.npz").is_file()

