import pytest

from app import assets, shapes

# (block ID, material, shape), written by hand.
CASES = [
    ("tuff_brick_stairs", "tuff_bricks", "stairs"),
    ("pale_oak_stairs", "pale_oak_planks", "stairs"),
    ("pale_oak_planks", "pale_oak_planks", "cube"),
    ("pale_oak_fence", "pale_oak_planks", "fence"),
    ("spruce_trapdoor", "spruce_planks", "trapdoor"),
    ("dark_oak_door", "dark_oak_planks", "door"),
    ("oak_fence_gate", "oak_planks", "fence_gate"),
    ("bamboo_slab", "bamboo_planks", "slab"),
    ("bamboo_mosaic_slab", "bamboo_mosaic", "slab"),
    ("polished_tuff_wall", "polished_tuff", "wall"),
    ("stone_brick_wall", "stone_bricks", "wall"),
    ("cobblestone_slab", "cobblestone", "slab"),
    ("deepslate_tile_stairs", "deepslate_tiles", "stairs"),
    ("nether_brick_fence", "nether_bricks", "fence"),
    ("quartz_stairs", "quartz_block", "stairs"),
    ("purpur_slab", "purpur_block", "slab"),
    ("smooth_quartz_slab", "smooth_quartz", "slab"),
    ("petrified_oak_slab", "oak_planks", "slab"),
    ("glass_pane", "glass", "pane"),
    ("white_stained_glass_pane", "white_stained_glass", "pane"),
    ("iron_bars", "iron_block", "pane"),
    ("copper_door", "copper_block", "door"),
    ("waxed_exposed_copper_trapdoor", "waxed_exposed_copper", "trapdoor"),
    ("white_carpet", "white_wool", "other"),
    ("moss_carpet", "moss_block", "other"),
    ("oak_button", "oak_planks", "other"),
    ("light_weighted_pressure_plate", "gold_block", "other"),
    ("oak_log", "oak_log", "pillar"),
    ("oak_shelf", "oak_shelf", "cube"),
    ("stone_slab", "stone", "slab"),
    ("white_wool_stairs", "white_wool", "stairs"),    # not in the database: shape from the name
    ("torch", "torch", "other"),
]


@pytest.mark.parametrize("bid,material,shape", CASES)
def test_hand_written_cases(bid, material, shape):
    assert shapes.derive_material(bid, assets.block_id_set()) == material
    assert shapes.material_of(bid) == material
    assert shapes.shape_of(bid) == shape


def test_table_covers_every_block():
    t = shapes.table()
    assert len(t) == len(assets.block_ids()) == 1213
    assert set(t) == set(assets.block_ids())
    assert all(e["shape"] in shapes.SHAPES for e in t.values())
    assert all(e["material"] in t for e in t.values())   # every material is itself a valid block


def test_compose():
    assert shapes.compose("tuff_bricks", "stairs") == {"block_id": "tuff_brick_stairs", "exact": True, "reason": ""}
    assert shapes.compose("pale_oak_planks", "fence")["block_id"] == "pale_oak_fence"
    assert shapes.compose("pale_oak_planks", "cube")["block_id"] == "pale_oak_planks"
    assert shapes.compose("oak_log", "cube")["block_id"] == "oak_log"            # pillar counts as a full cube
    r = shapes.compose("tuff_bricks", "fence")
    assert r == {"block_id": "tuff_bricks", "exact": False, "reason": "no fence exists for tuff_bricks"}
    r = shapes.compose("oak_planks", "other")
    assert not r["exact"] and "oak_button" in r["reason"]
