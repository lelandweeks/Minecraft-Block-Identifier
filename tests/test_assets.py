from app import assets


def test_block_id_count():
    assert len(assets.block_ids()) == 1213


def test_repair_id():
    assert assets.repair_id("minecraft:Oak Planks") == "oak_planks"
    assert assets.repair_id("oak_plank") == "oak_planks"
    assert assets.repair_id("definitely_not_a_block_xyz") is None


def test_reference_images_are_128():
    for mode in ("render", "texture"):
        img = assets.reference_image("stone", mode)
        assert img is not None and img.size == (128, 128)
