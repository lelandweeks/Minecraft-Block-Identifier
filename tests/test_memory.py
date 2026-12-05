"""Project memory (app/memory.py + pipeline): example choice, the no-model baseline, and that an empty memory leaves
the requests byte-identical (so cached answers still apply)."""
import asyncio
import json

import numpy as np
from PIL import Image

from app import lookup, memory, pipeline
from app.client import ToolResult


def tex(block_id: str, side: int = 48) -> Image.Image:
    arr, _ = lookup.load_texture(block_id)
    return Image.fromarray(arr[..., :3].astype(np.uint8), "RGB").resize((side, side), Image.NEAREST)


class FakeClient:
    def __init__(self):
        self.calls = []

    async def call_tool(self, **kw):
        self.calls.append(json.dumps({k: kw[k] for k in ("system", "messages", "tool")}, sort_keys=True))
        if kw["tool"]["name"] == "report_shape_and_guesses":
            data = {"shape": "cube", "shape_confidence": 0.9, "reason": "r",
                    "materials": [{"material": "stone", "confidence": 0.5}]}
        else:
            data = {"top3": [{"material": "stone", "confidence": 0.6}], "reason": "r"}
        return ToolResult(data, {}, 0.0, cached=True)


def run(mem, gate=None):
    c = FakeClient()
    shot = Image.new("RGB", (200, 200), (90, 90, 90))
    shot.paste(tex("stone", 60), (70, 70))
    res, _ = asyncio.run(pipeline.identify_box(c, shot, [70, 70, 130, 130], "F", "medium",
                                               model="claude-fable-5-2", memory=mem, memory_gate=gate))
    return c.calls, res


def test_gate_drops_far_examples_and_none_left_is_byte_identical():
    near, far = memory.Confirmed("stone", tex("stone")), memory.Confirmed("gold_block", tex("gold_block"))
    target = memory.colour_feature(tex("stone", 60))
    assert memory.distance(near, target) < 5 < 40 < memory.distance(far, target)
    assert memory.gated([near, far], target, 20.0) == [near] and memory.gated([near, far], target, None) == [near, far]
    calls, res = run([near, far], gate=20.0)
    assert res["memory"]["examples"] == ["stone"] and res["memory"]["gated_out"] == 1
    assert "Option: gold_block" not in calls[1]
    only_far, r = run([far], gate=20.0)                      # nothing close: the plain pipeline's request
    assert only_far == run(None)[0] and r["memory"]["examples"] == []
    assert run([far], gate="default")[1]["memory"]["gate"] == memory.GATE_DISTANCE


def test_empty_memory_is_byte_identical():
    none_calls, r0 = run(None)
    empty_calls, r1 = run([])
    assert none_calls == empty_calls and r0["memory"] is None and r1["memory"] is None


def test_memory_adds_examples_and_options():
    mem = [memory.Confirmed("andesite", tex("andesite")), memory.Confirmed("oak_stairs", tex("oak_planks"))]
    calls, res = run(mem)
    base, _ = run(None)
    assert calls != base
    for c in calls:   # both calls carry the examples, worded as evidence
        assert "confirmed by the builder in this build" in c.lower() and "not a restriction" in c
    assert "Option: oak_planks" in calls[1] and "Option: andesite" in calls[1]
    assert res["memory"]["examples"] and res["memory"]["nearest_confirmed"] in ("andesite", "oak_stairs")


def test_choose_examples_nearest_and_capped_per_id():
    mem = [memory.Confirmed("stone", tex("stone")) for _ in range(3)] + [
        memory.Confirmed("andesite", tex("andesite")), memory.Confirmed("gold_block", tex("gold_block"))]
    target = memory.colour_feature(tex("stone", 60))
    ex = memory.choose_examples(mem, target, n=3, per_id=2)
    assert [c.block_id for c in ex] == ["stone", "stone", "andesite"]
    assert memory.nearest_block(mem, target) == "stone"
    assert memory.option_materials([memory.Confirmed("oak_stairs", tex("oak_planks"))], target) == ["oak_planks"]
    assert memory.nearest_block([], target) is None


def test_server_decodes_memory(monkeypatch):
    """/api/identify_box turns the page's confirmations into Confirmed crops with their own screenshot's correction."""
    import base64
    import io

    from fastapi.testclient import TestClient

    from app import main
    seen = {}

    async def fake_voted(client, img, box, method, votes=1, **kw):
        seen["memory"] = kw.get("memory")
        return {"materials_top3": [{"material": "stone", "confidence": 0.5}], "shape": "cube",
                "shape_confidence": 0.9}, {"cost": 0.0}

    monkeypatch.setattr(main.pipeline, "identify_box_voted", fake_voted)
    monkeypatch.setattr(main, "get_client", lambda: type("C", (), {"spend": type("S", (), {"summary": lambda s: ""})()})())
    buf = io.BytesIO()
    tex("andesite").save(buf, "PNG")
    crop = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    shot = io.BytesIO()
    Image.new("RGB", (64, 64), (100, 100, 100)).save(shot, "PNG")
    c = TestClient(main.app)
    sid = c.post("/api/screenshot", files={"file": ("s.png", shot.getvalue(), "image/png")}).json()["id"]
    mem = [{"block_id": "andesite", "crop": crop, "correction": {"gain": 1.5, "factors": [1, 1, 1]}},
           {"block_id": "not_a_block", "crop": crop}]
    r = c.post("/api/identify_box", data={"screenshot_id": sid, "box": "[0,0,32,32]", "memory": json.dumps(mem)})
    assert r.status_code == 200, r.text
    assert [m.block_id for m in seen["memory"]] == ["andesite"]
    assert np.asarray(seen["memory"][0].crop).mean() > np.asarray(tex("andesite")).mean()   # gain applied
    r = c.post("/api/identify_box", data={"screenshot_id": sid, "box": "[0,0,32,32]"})
    assert r.status_code == 200 and seen["memory"] is None
