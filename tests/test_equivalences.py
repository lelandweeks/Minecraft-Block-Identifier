from eval.equivalences import same_look


def test_look_identical_pairs():
    assert same_look("infested_stone", "stone")
    assert same_look("waxed_copper_block", "copper_block")
    assert same_look("petrified_oak_slab", "oak_slab")
    assert not same_look("chest", "trapped_chest")
    assert not same_look("stone", "smooth_stone")


def test_same_visible_texture_is_generated_from_side_faces():
    from eval.equivalences import same_visible_texture
    from eval.same_texture import shape_class, side_key
    from app import matlookup
    assert same_visible_texture("oak_log", "oak_wood") and same_visible_texture("stone", "infested_stone")
    assert not same_visible_texture("oak_planks", "oak_stairs")          # same texture, different shape
    assert not same_visible_texture("stone", "cobblestone")
    bj = matlookup._blocks_json()
    assert side_key(bj["oak_log"]) == side_key(bj["oak_wood"]) and shape_class("oak_log") == shape_class("oak_wood")
