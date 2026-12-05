from pathlib import Path

from PIL import Image

from app.model3d import reconstruct as RC


def shot(w, h, sw, sh):
    return RC.Shot("s", Path("s.png"), Image.new("RGB", (w, h)), Image.new("RGB", (sw, sh)))


def test_to_spec_scales_evidence_and_fills_views():
    shots = [shot(2000, 1000, 1000, 500)]
    data = {"views": [], "parts": [
        {"name": "wall", "block_id": "minecraft:stone_bricks",
         "shape": {"kind": "box", "from": [0, 0, 0], "to": [4, 3, 0], "facing": None, "half": None, "climb": None,
                   "roof": None, "ridge": None, "open_faces": None},
         "evidence": [{"screenshot": 1, "box": [10, 10, 110, 60], "block": [20, 20, 30, 30]},
                      {"screenshot": 2, "box": [0, 0, 5, 5], "block": [0, 0, 1, 1]}]},
        {"name": "back", "block_id": None,
         "shape": {"kind": "box", "from": [0, 0, 5], "to": [4, 3, 5], "facing": None, "half": None, "climb": None,
                   "roof": None, "ridge": None, "open_faces": None}, "evidence": []}]}
    sp, w = RC.to_spec(data, shots, [{"side": "front", "elevation_deg": 20}])
    p = sp.parts[0]
    assert p.block_id == "stone_bricks" and len(p.evidence) == 1
    assert p.evidence[0].box == [20.0, 20.0, 220.0, 120.0] and p.evidence[0].block == [40.0, 40.0, 60.0, 60.0]
    assert sp.parts[1].state == "unknown"
    assert sp.views[0].side == "front" and sp.views[0].screenshot == 1
    # round trip into the prompt goes back to sent pixels
    assert '"box":[10,10,110,60]' in RC.spec_for_prompt(sp, shots)
    assert RC.renders_for(sp)[0][1].size == (RC.RENDER_SIZE, RC.RENDER_SIZE)
