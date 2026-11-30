from eval.equivalences import same_look


def test_look_identical_pairs():
    assert same_look("infested_stone", "stone")
    assert same_look("waxed_copper_block", "copper_block")
    assert same_look("petrified_oak_slab", "oak_slab")
    assert not same_look("chest", "trapped_chest")
    assert not same_look("stone", "smooth_stone")
