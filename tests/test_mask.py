import numpy as np
from PIL import Image

from app import mask, matlookup
from tests.test_matlookup import _face

SIDE = 128


def _scene(face: str, background: tuple[int, int, int], shape: str, brightness: float = 0.8) -> Image.Image:
    """A 16x16 face texture drawn as `shape` over a flat background, upscaled to SIDE."""
    tex = _face(face, brightness)
    out = np.empty_like(tex)
    out[:] = background
    if shape == "cube":
        out = tex
    elif shape == "stairs":      # top-left quarter empty
        out[8:, :] = tex[8:, :]
        out[:8, 8:] = tex[:8, 8:]
    elif shape == "slab":        # bottom half
        out[8:, :] = tex[8:, :]
    elif shape == "post":        # 6 texels wide, full height
        out[:, 5:11] = tex[:, 5:11]
    return Image.fromarray(out).resize((SIDE, SIDE), Image.NEAREST)


def test_full_faces_have_no_background():
    # One texture fills the box: ore spots, plank grain and cobblestone gaps all stay block.
    for face in ("stone", "oak_planks", "cobblestone", "diamond_ore", "gold_ore", "crimson_stem"):
        m = mask.foreground(_scene(face, (0, 0, 0), "cube"))
        assert not m.background and m.fill == 1.0, face


def test_backdrop_is_found_whatever_its_colour():
    # Black backdrop (shape wall) and sky blue (a real build): the same rule finds both.
    for bg in ((8, 8, 12), (120, 165, 255)):
        m = mask.foreground(_scene("stone_bricks", bg, "stairs"))
        assert m.background and abs(m.fill - 0.75) < 0.06, (bg, m.fill)
        m = mask.foreground(_scene("oak_planks", bg, "slab"))
        assert m.background and abs(m.fill - 0.5) < 0.06, (bg, m.fill)


def test_block_is_the_centre_group():
    m = mask.foreground(_scene("spruce_planks", (120, 165, 255), "post"))
    assert m.background and m.block[mask.GRID // 2, mask.GRID // 2] and not m.block[mask.GRID // 2, 1]
    assert m.region < matlookup.MIN_REGION          # too narrow for pattern


def test_masked_lookup_finds_the_material_on_a_backdrop():
    for face, mat, shape in (("stone_bricks", "stone_bricks", "stairs"), ("cobblestone", "cobblestone", "stairs")):
        crop = _scene(face, (8, 8, 12), shape)
        r = matlookup.lookup_materials(crop, k=5)
        assert r["mode"] == "colour+pattern on block pixels" and r["top"][0]["material"] == mat, (face, r["top"][:3])


def test_full_face_lookup_is_unchanged_by_the_mask():
    crop = _scene("tuff_bricks", (0, 0, 0), "cube")
    a = matlookup.lookup_materials(crop, k=10, mask=False)
    b = matlookup.lookup_materials(crop, k=10, mask=True)
    assert [x["material"] for x in a["top"]] == [x["material"] for x in b["top"]]
    assert [x["distance"] for x in a["top"]] == [x["distance"] for x in b["top"]]


def test_shape_filter_drops_other_only_materials_for_building_shapes():
    from app import matlookup, shapes
    assert {"gray_bed", "white_banner", "redstone_wire", "iron_chain"} <= shapes.other_only()
    assert "oak_planks" not in shapes.other_only() and "glass" not in shapes.other_only()
    arr = matlookup._load_face(matlookup.settings.face_textures_dir / "gray_wool.png")[..., :3].astype("uint8")
    from PIL import Image
    crop = Image.fromarray(arr).resize((64, 64), Image.NEAREST)
    on = matlookup.lookup_materials(crop, k=40, shape="cube", shape_filter=True)["top"]
    assert on and not any(x["material"] in shapes.other_only() for x in on)
    off = matlookup.lookup_materials(crop, k=40, shape="cube")["top"]
    assert any(x["material"] in shapes.other_only() for x in off)       # gray_bed, gray_banner, ...
    assert matlookup.lookup_materials(crop, k=40, shape="other", shape_filter=True)["top"] == off   # not a building shape
