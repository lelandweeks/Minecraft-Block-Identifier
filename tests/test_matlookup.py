import numpy as np
from PIL import Image

from app import matlookup, pattern, shapes


def _face(name: str, brightness: float = 1.0) -> np.ndarray:
    arr = matlookup._load_face(matlookup.settings.face_textures_dir / f"{name}.png")
    return np.clip(arr[..., :3] * brightness, 0, 255).astype(np.uint8)


def _crop(rgb: np.ndarray, side: int = 134) -> Image.Image:
    return Image.fromarray(rgb).resize((side, side), Image.NEAREST)


def test_every_material_indexed_with_its_stored_face():
    idx = matlookup.index("all")
    assert len(idx.materials) == len(shapes.materials())
    base = matlookup.index("base")
    assert len(base.faces) == len(base.materials) == len(idx.materials)
    oak_log = {f["face"]: f["label"] for f in idx.faces if f["material"] == "oak_log"}
    assert oak_log == {"oak_log": "side face", "oak_log_top": "top/bottom face"}
    planks = {f["face"] for f in idx.faces if f["material"] == "oak_planks"}
    assert {"oak_planks", "oak_door_bottom", "oak_trapdoor"} <= planks


def test_ncc_finds_shift_rotation_and_mirror():
    tex = _face("oak_planks")
    bank = pattern.build_bank(pattern.luminance(np.dstack([tex, np.full(tex.shape[:2], 255)])[None].astype(float)), 4)
    tiled = np.tile(tex, (2, 2, 1))
    for img, sym, shift in ((tiled[3:19, 5:21], "rot0", (3, 5)), (np.rot90(tex).copy(), "rot90", (0, 0)),
                            (tex[:, ::-1].copy(), "rot0+mirror", (0, 0))):
        r = pattern.match(pattern.query_lum(_crop(img), 4), bank, margin=1, max_shift=8)
        assert r.score[0] > 0.98 and pattern.DIHEDRAL_NAMES[r.sym[0]] == sym and tuple(r.shift[0]) == shift


def test_darkened_faces_find_their_material():
    # In-game faces are darker than the flat texture; NCC and the brightness gain absorb that.
    for face, mat in (("tuff_bricks", "tuff_bricks"), ("furnace_front", "furnace"), ("stone_bricks", "stone_bricks"),
                      ("pale_oak_planks", "pale_oak_planks"), ("cobblestone", "cobblestone")):
        top = matlookup.lookup_materials(_crop(_face(face, 0.7)), k=3)["top"]
        assert top[0]["material"] == mat, (face, top)
    r = matlookup.lookup_materials(_crop(_face("furnace_front", 0.8)), k=1)
    assert r["top"][0]["face_label"] == "front face"


def test_not_one_face_falls_back_to_colour_only():
    wide = Image.fromarray(np.tile(_face("tuff_bricks", 0.8), (1, 3, 1))).resize((300, 100), Image.NEAREST)
    r = matlookup.lookup_materials(wide, k=5)
    assert r["mode"].startswith("colour only")
    # Unmasked (PR #3) lookup: a shape that is not a full cube switches to colour only.
    assert matlookup.lookup_materials(_crop(_face("tuff_bricks")), k=1, shape="stairs", mask=False)["mode"].startswith("colour only")
    assert matlookup.lookup_materials(_crop(_face("tuff_bricks")), k=1, shape="pillar", mask=False)["mode"] == "colour+pattern"
    # Masked lookup (default): the shape is not used; a full face keeps colour + pattern.
    assert matlookup.lookup_materials(_crop(_face("tuff_bricks")), k=1, shape="stairs")["mode"] == "colour+pattern"


def test_identical_textures_collapse_to_their_owner():
    # stone_bricks = infested_stone_bricks; bookshelf's top face = oak_planks; lever's face = cobblestone.
    for face, mat, twins in (("stone_bricks", "stone_bricks", {"infested_stone_bricks"}),
                             ("oak_planks", "oak_planks", {"bookshelf", "petrified_oak_slab"}),
                             ("cobblestone", "cobblestone", {"infested_cobblestone", "lever"})):
        top = [x["material"] for x in matlookup.lookup_materials(_crop(_face(face, 0.8)), k=10)["top"]]
        assert top[0] == mat and not (twins & set(top)), (face, top)
