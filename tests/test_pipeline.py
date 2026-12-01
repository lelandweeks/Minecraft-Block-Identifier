import asyncio
from dataclasses import dataclass

import numpy as np
from PIL import Image

from app import matlookup, pipeline
from app.client import ToolResult


@dataclass
class FakeClient:
    """Returns canned tool inputs; records what was sent."""
    shape: str
    guesses: list
    pick: list
    sent: list

    async def call_tool(self, *, system, messages, tool, max_tokens=2048, model=None, effort=None, sample=0):
        self.sent.append((tool["name"], messages, model))
        u = {"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
        if tool["name"] == pipeline.TOOL_CALL1["name"]:
            data = {"shape": self.shape, "shape_confidence": 0.9, "reason": "r1",
                    "materials": [{"material": m, "confidence": 0.8} for m in self.guesses]}
        else:
            data = {"top3": [{"material": m, "confidence": c} for m, c in self.pick], "reason": "r2"}
        return ToolResult(data, u, 0.001, cached=False)


def _wall(face: str) -> tuple[Image.Image, list[int]]:
    arr = matlookup._load_face(matlookup.settings.face_textures_dir / f"{face}.png")[..., :3].astype(np.uint8)
    tile = Image.fromarray(arr).resize((64, 64), Image.NEAREST)
    img = Image.new("RGB", (192, 192), (40, 40, 40))
    img.paste(tile, (64, 64))
    return img, [64, 64, 128, 128]


def test_pipeline_composes_material_and_shape():
    img, box = _wall("tuff_bricks")
    fc = FakeClient("stairs", ["tuff_brick_stairs", "stone_bricks"], [("tuff_bricks", 0.9), ("stone_bricks", 0.3)], [])
    res, cost = asyncio.run(pipeline.identify_box(fc, img, box, "F"))
    assert res["block_id"] == "tuff_brick_stairs" and res["exact"]
    assert res["model_guesses"][0]["material"] == "tuff_bricks"          # block ID mapped to its material
    assert "tuff_bricks" in res["options"] and len(res["options"]) <= pipeline.MAX_OPTIONS
    assert res["lookup"]["top"][0]["material"] == "tuff_bricks"
    assert cost["cost"] == 0.002
    # call 2 shows each option twice (flat texture + block picture) after the crop
    n_images = sum(1 for b in fc.sent[1][1][0]["content"] if b["type"] == "image")
    assert n_images == 1 + 2 * len(res["options"])


def test_missing_combination_returns_base_block_and_is_unsure():
    img, box = _wall("tuff_bricks")
    fc = FakeClient("fence", ["tuff_bricks"], [("tuff_bricks", 0.95)], [])
    res, _ = asyncio.run(pipeline.identify_box(fc, img, box, "F"))
    assert res["block_id"] == "tuff_bricks" and not res["exact"] and res["unsure"]
    assert "no fence exists for tuff_bricks" in res["unsure_reasons"]


def test_option_set_caps_without_dropping_model_guesses():
    lk = [f"m{i}" for i in range(10)]
    assert pipeline.option_set(lk, ["m1", "x", "y"]) == lk + ["x", "y"]
    assert len(pipeline.option_set(lk, ["a", "b", "c"])) == 13


def test_views_outline_and_upscale():
    img, box = _wall("stone")
    view, crop = pipeline.make_views(img, box)
    assert min(view.size) >= pipeline.CONTEXT_MIN and min(crop.size) >= pipeline.CROP_MIN
    assert view.getpixel((view.width // 3 - 2, view.height // 2)) == pipeline.OUTLINE   # just outside the box
    assert view.getpixel((view.width // 3 + 2, view.height // 2)) != pipeline.OUTLINE   # box itself not covered


def test_to_material():
    assert pipeline.to_material("minecraft:Oak Stairs") == "oak_planks"
    assert pipeline.to_material("tuff_bricks") == "tuff_bricks"
    assert pipeline.to_material("definitely_not_a_block") is None


def test_h_skips_the_material_call_and_h2_calls_it_only_when_close():
    img, box = _wall("tuff_bricks")
    fc = FakeClient("stairs", ["stone_bricks"], [("stone_bricks", 0.9)], [])
    res, cost = asyncio.run(pipeline.identify_box(fc, img, box, "H"))
    assert len(fc.sent) == 1 and not res["material_call"]
    assert res["block_id"] == "tuff_brick_stairs" and res["materials_top3"][0]["confidence"] is None
    fc = FakeClient("stairs", ["stone_bricks"], [("stone_bricks", 0.9)], [])
    res, _ = asyncio.run(pipeline.identify_box(fc, img, box, "H2", close=0.0))     # never close
    assert len(fc.sent) == 1 and res["material"] == "tuff_bricks"
    fc = FakeClient("stairs", ["stone_bricks"], [("stone_bricks", 0.9)], [])
    res, _ = asyncio.run(pipeline.identify_box(fc, img, box, "H2", close=float("inf")))   # always close
    assert len(fc.sent) == 2 and res["material_call"] and res["material"] == "stone_bricks"
    assert len(res["options"]) == pipeline.H2_OPTIONS and res["block_id"] == "stone_brick_stairs"


def test_h3_lookup_decides_full_cubes_and_the_model_the_rest():
    img, box = _wall("tuff_bricks")
    # Full cube filling the box: the lookup's top material, no material call.
    fc = FakeClient("cube", ["stone_bricks"], [("stone_bricks", 0.9)], [])
    res, cost = asyncio.run(pipeline.identify_box(fc, img, box, "H3"))
    assert len(fc.sent) == 1 and not res["material_call"] and res["block_id"] == "tuff_bricks"
    assert res["mask_fill"] >= pipeline.H3_FILL
    # Not a cube: call 2 decides among the lookup's top 10 plus the model's guesses.
    fc = FakeClient("stairs", ["stone_bricks"], [("stone_bricks", 0.9)], [])
    res, _ = asyncio.run(pipeline.identify_box(fc, img, box, "H3"))
    assert len(fc.sent) == 2 and res["material_call"] and res["block_id"] == "stone_brick_stairs"
    assert "stone_bricks" in res["options"] and "tuff_bricks" in res["options"]


def test_shape_examples_lead_call_1_and_are_cached():
    img, box = _wall("tuff_bricks")
    fc = FakeClient("cube", ["tuff_bricks"], [("tuff_bricks", 0.9)], [])
    asyncio.run(pipeline.identify_box(fc, img, box, "H3"))
    content = fc.sent[0][1][0]["content"]
    n = len(pipeline.SHAPE_EXAMPLES)
    assert sum(b["type"] == "image" for b in content[:2 * n + 2]) == n
    assert content[2 * n + 1]["text"] == pipeline.SHAPE_GUIDANCE and "cache_control" in content[2 * n + 1]
    fc = FakeClient("cube", ["tuff_bricks"], [("tuff_bricks", 0.9)], [])
    asyncio.run(pipeline.identify_box(fc, img, box, "H3", examples=False))
    assert fc.sent[0][1][0]["content"][0]["text"].startswith("Context view")


def test_model_setting_replaces_the_methods_model_and_its_unsure_rule():
    img, box = _wall("tuff_bricks")
    fc = FakeClient("stairs", ["tuff_bricks"], [("tuff_bricks", 0.9)], [])
    res, _ = asyncio.run(pipeline.identify_box(fc, img, box, "F", model="claude-opus-5-5"))
    assert {m for _, _, m in fc.sent} == {"claude-opus-5-5"} and res["model"] == "claude-opus-5-5"
    fc = FakeClient("stairs", ["tuff_bricks"], [("tuff_bricks", 0.9)], [])
    asyncio.run(pipeline.identify_box(fc, img, box, "F"))
    assert {m for _, _, m in fc.sent} == {pipeline.MODELS["F"]}
    # F with Sonnet is PR #3's G, so it uses G's rule; a model without its own rule uses the method's.
    assert pipeline.unsure_rule("F", "claude-sonnet-5-5") == pipeline.settings.unsure_fg["G"]
    assert pipeline.unsure_rule("F", "claude-opus-5-5") == pipeline.settings.unsure_fg["F"]


def test_vote_takes_majority_material_and_shape():
    def r(mat, shape, conf=0.8):
        return {"material": mat, "shape": shape, "block_id": pipeline.shapes.compose(mat, shape)["block_id"],
                "materials_top3": [{"material": mat, "confidence": conf}], "shape_confidence": 0.9,
                "unsure_reasons": []}
    v = pipeline.vote([r("stone_bricks", "stairs"), r("tuff_bricks", "stairs"), r("stone_bricks", "slab")])
    assert v["block_id"] == "stone_brick_stairs" and v["agreement"] == 1 and v["unsure"]
    v = pipeline.vote([r("spruce_planks", "slab"), r("spruce_planks", "slab"), r("oak_planks", "slab")])
    assert v["block_id"] == "spruce_slab" and v["agreement"] == 2 and v["materials_top3"][0]["material"] == "spruce_planks"
    v = pipeline.vote([r("stone", "cube"), r("andesite", "slab"), r("diorite", "wall")])
    assert v["block_id"] == "stone" and v["agreement"] == 1          # all different: the first run's answer


def test_pr5_options_change_the_request_and_defaults_do_not():
    img, box = _wall("tuff_bricks")
    base = FakeClient("stairs", ["tuff_bricks"], [("tuff_bricks", 0.9)], [])
    asyncio.run(pipeline.identify_box(base, img, box, "F"))
    opt = FakeClient("stairs", ["tuff_bricks"], [("tuff_bricks", 0.9)], [])
    res, _ = asyncio.run(pipeline.identify_box(opt, img, box, "F", context=True, n_options=20,
                                               palette=[{"block_id": "tuff_bricks", "where": "walls"}]))
    n_img = lambda sent: sum(b["type"] == "image" for b in sent[0][1][0]["content"])  # noqa: E731
    assert n_img(opt.sent) == n_img(base.sent) + 1                                  # whole screenshot added
    texts = [b.get("text", "") for b in opt.sent[1][1][0]["content"]]
    assert any(t.startswith("Blocks likely in this build") and "a hint, not a restriction" in t for t in texts)
    assert len(res["options"]) > 13 and len(res["options"]) <= 20


def test_top3_blocks_compose_each_material_with_the_shape():
    from app.main import top3_blocks
    r = {"shape": "stairs", "shape_confidence": 0.5,
         "materials_top3": [{"material": "tuff_bricks", "confidence": 0.8}, {"material": "stone_bricks", "confidence": 0.4},
                            {"material": "stone", "confidence": 0.2}]}
    out = top3_blocks(r)
    assert [x["block_id"] for x in out] == ["tuff_brick_stairs", "stone_brick_stairs", "stone_stairs"]
    assert out[0]["confidence"] == 0.4


def test_agreement_rule_flags_unless_all_runs_agree_on_material_and_shape():
    def r(mat, shape):
        return {"material": mat, "shape": shape, "block_id": pipeline.shapes.compose(mat, shape)["block_id"],
                "materials_top3": [{"material": mat, "confidence": 0.9}], "shape_confidence": 0.9,
                "unsure_reasons": ["low shape confidence (0.10 < 0.55)"]}
    rule = {"kind": "agreement"}
    v = pipeline.vote([r("stone", "cube")] * 3, rule)
    assert v["agreement"] == 3 and not v["unsure"] and v["unsure_reasons"] == []      # confidences are ignored
    v = pipeline.vote([r("oak_log", "cube"), r("oak_log", "pillar"), r("oak_log", "cube")], rule)
    assert v["agreement"] == 2 and v["block_agreement"] == 3 and v["unsure"]           # same block, shapes differ
