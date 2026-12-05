import pytest

from app.model3d import spec as S


def part(kind, frm, to=None, **shape):
    sh = {"kind": kind, "from": frm, "to": to, **shape}
    return {"name": kind, "block_id": "stone", "shape": sh,
            "evidence": [{"screenshot": 1, "box": [0, 0, 10, 10], "block": [1, 1, 3, 3]}]}


def build(*parts):
    return {"screenshots": ["a"], "parts": list(parts)}


def test_box_and_overwrite():
    sp, _ = S.validate(build(part("box", [0, 0, 0], [2, 1, 2]), part("block", [1, 1, 1])))
    v = S.voxels(sp)
    assert len(v) == 18
    assert v[(1, 1, 1)].part == 1 and v[(0, 0, 0)].part == 0


def test_hollow_box_open_top():
    sp, _ = S.validate(build(part("hollow_box", [0, 0, 0], [4, 3, 4], open_faces=["top"])))
    v = S.voxels(sp)
    assert (2, 3, 2) not in v and (2, 0, 2) in v and (0, 3, 2) in v and (2, 2, 2) not in v


def test_unknown_part_has_no_block():
    p = part("box", [0, 0, 0], [1, 1, 1])
    p["evidence"] = []
    sp, _ = S.validate(build(p))
    assert sp.parts[0].block_id is None and sp.parts[0].state == "unknown"
    assert S.counts(sp)["unknown_blocks"] == 8


def test_strict_rejects_unknown_keys_and_bad_kind():
    p = part("box", [0, 0, 0], [1, 1, 1])
    p["colour"] = "red"
    with pytest.raises(S.SpecError):
        S.validate(build(p))
    with pytest.raises(S.SpecError):
        S.validate(build(part("sphere", [0, 0, 0])))


def test_stairs_need_facing_and_climb():
    with pytest.raises(S.SpecError):
        S.validate(build(part("stairs", [0, 0, 0], [3, 0, 0])))
    sp, _ = S.validate(build(part("stairs", [0, 0, 0], [0, 2, 2], facing="back", climb=True)))
    v = S.voxels(sp)
    assert set(v) == {(0, 0, 0), (0, 1, 1), (0, 2, 2)}
    assert all(x.facing == "back" for x in v.values())


def test_gable_roof_odd_width_has_cap_and_height_recomputed():
    sp, _ = S.validate(build(part("roof", [0, 5, 0], [2, 99 % 96, 4], roof="gable", ridge="x")))
    v = S.voxels(sp)
    assert v[(0, 5, 0)].form == "stairs" and v[(0, 5, 0)].facing == "back"
    assert v[(0, 5, 4)].facing == "front"
    assert v[(0, 7, 2)].form == "slab"
    assert sp.parts[0].shape.to[1] == 7


def test_shed_roof_climbs_towards_facing():
    sp, _ = S.validate(build(part("roof", [0, 3, 0], [1, 3, 2], roof="shed", facing="back")))
    v = S.voxels(sp)
    assert (0, 3, 0) in v and (0, 4, 1) in v and (0, 5, 2) in v


def test_evidence_for_missing_screenshot_dropped():
    p = part("box", [0, 0, 0])
    p["evidence"][0]["screenshot"] = 3
    sp, w = S.validate(build(p), n_screenshots=1)
    assert sp.parts[0].state == "unknown" and w


def test_invalid_block_id_errors_and_repair():
    with pytest.raises(S.SpecError):
        S.validate(build(part("box", [0, 0, 0])), valid_block=lambda b: None)
    sp, w = S.validate(build(part("box", [0, 0, 0])), valid_block=lambda b: "cobblestone")
    assert sp.parts[0].block_id == "cobblestone" and w


def test_part_cap():
    with pytest.raises(S.SpecError):
        S.validate(build(*[part("block", [i % 90, 0, 0]) for i in range(81)]))


def test_cell_boxes_forms():
    assert len(S.cell_boxes(S.Voxel(0, "stairs", "back", "bottom"))) == 2
    assert S.cell_boxes(S.Voxel(0, "slab", None, "top"))[0][0][1] == 0.5
    assert len(S.cell_boxes(S.Voxel(0, "post"), lambda dx, dz: dx == 1)) == 2


def test_lenient_drops_bad_part_and_clears_bad_id():
    bad = part("stairs", [0, 0, 0], [3, 0, 0])            # no facing
    odd = part("box", [0, 0, 0])
    odd["shape"]["kind"] = "sphere"                       # schema error
    sp, w = S.validate(build(part("box", [0, 0, 0]), bad, odd), valid_block=lambda b: None, lenient=True)
    assert len(sp.parts) == 1 and sp.parts[0].block_id is None and sp.parts[0].evidence and len(w) == 3
