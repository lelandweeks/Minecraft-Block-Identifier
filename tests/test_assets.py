from app import assets


def test_block_id_count():
    assert len(assets.block_ids()) == 1213


def test_repair_id():
    assert assets.repair_id("minecraft:Oak Planks") == "oak_planks"
    assert assets.repair_id("oak_plank") == "oak_planks"
    assert assets.repair_id("definitely_not_a_block_xyz") is None


def test_clean_ids_dedupes_and_caps():
    out = assets.clean_ids(["stone", "minecraft:stone", "bogus_zzz", "dirt", "sand", "gravel"], limit=3)
    assert out == ["stone", "dirt", "sand"]


def test_lookalikes_include_stem_and_cap():
    refs = assets.select_references(["pale_oak_planks"])
    assert refs[0] == "pale_oak_planks"
    assert any(r.startswith("pale_oak_") and r != "pale_oak_planks" for r in refs)
    assert len(refs) == 12


def test_reference_images_are_128():
    for mode in ("render", "texture"):
        img = assets.reference_image("stone", mode)
        assert img is not None and img.size == (128, 128)
