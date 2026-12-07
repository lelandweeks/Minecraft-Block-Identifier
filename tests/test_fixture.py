import io
import json

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app import fixture
from app.main import app

LAY = fixture.layout()
S, OX, OY = 20.0, 30.0, 40.0   # 20 px per block, top-left marker center at (30, 40)


def _clicks():
    return {n: [OX + S * LAY["markers"][n]["u"], OY + S * LAY["markers"][n]["v"]] for n in LAY["marker_click_order"]}


def test_layout_has_36_cells_and_corner_markers():
    assert LAY["n_cells"] == len(LAY["cells"]) == 36
    m = LAY["markers"]
    assert m["top-left"] == {"u": 0.0, "v": 0.0}
    assert m["top-right"]["v"] == 0 and m["bottom-left"]["u"] == 0
    us = [c["u"] for c in LAY["cells"]]; vs = [c["v"] for c in LAY["cells"]]
    assert 0 < min(us) and max(us) < m["top-right"]["u"] and 0 < min(vs) and max(vs) < m["bottom-left"]["v"]


def test_homography_recovers_an_affine_mapping():
    cells = fixture.cell_boxes(_clicks(), 2000, 2000)
    for c, l in zip(cells, LAY["cells"]):
        cx, cy = OX + S * l["u"], OY + S * l["v"]
        assert c["box"] == [int(np.floor(cx - S / 2)), int(np.floor(cy - S / 2)),
                            int(np.ceil(cx + S / 2)), int(np.ceil(cy + S / 2))], c


def test_perspective_boxes_shrink_with_distance():
    # Right side of the wall further away: boxes on the right are smaller.
    k = _clicks()
    k["top-right"][1] += 30; k["bottom-right"][1] -= 30
    cells = fixture.cell_boxes(k, 2000, 2000)
    left = next(c for c in cells if c["col"] == 0 and c["row"] == 0)
    right = next(c for c in cells if c["col"] == 7 and c["row"] == 0)
    assert (right["box"][3] - right["box"][1]) < (left["box"][3] - left["box"][1])


def test_save_endpoint_writes_fixture(tmp_path, monkeypatch):
    monkeypatch.setattr(fixture, "SAMPLES_DIR", tmp_path)
    monkeypatch.setattr(fixture, "REPO_ROOT", tmp_path.parent)
    buf = io.BytesIO(); Image.new("RGB", (600, 600)).save(buf, "PNG")
    client = TestClient(app)
    r = client.post("/api/fixture/preview", json={"clicks": _clicks(), "width": 600, "height": 600})
    assert r.status_code == 200 and len(r.json()["cells"]) == 36
    r = client.post("/api/fixture/save", files={"file": ("wall.png", buf.getvalue(), "image/png")},
                    data={"clicks": json.dumps(_clicks()), "name": "test_wall"})
    assert r.status_code == 200, r.text
    out = json.loads((tmp_path / "fixture_test_wall.json").read_text())
    assert out["kind"] == "shape_wall" and len(out["cells"]) == 36 and (tmp_path / "wall.png").is_file()
    assert client.post("/api/fixture/save", files={"file": ("w.png", buf.getvalue(), "image/png")},
                       data={"clicks": json.dumps(_clicks()), "name": "../evil"}).status_code == 400
