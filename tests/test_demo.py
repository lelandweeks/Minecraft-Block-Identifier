"""Demo mode (app/demo.py): the script's screenshot ids are the ids /api/screenshot gives the same files."""
import hashlib
import io
import json

import pytest
from PIL import Image

from app import demo


def test_steps_and_ids(tmp_path, monkeypatch):
    monkeypatch.setattr(demo, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(demo, "SCRIPT", tmp_path / "samples" / "demo_script.json")
    demo.screenshot_id.cache_clear()
    (tmp_path / "samples").mkdir()
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), (5, 6, 7)).save(buf, "PNG")
    (tmp_path / "samples" / "s.png").write_bytes(buf.getvalue())
    assert demo.load() == []
    demo.SCRIPT.write_text(json.dumps({"steps": [{"screenshot": "samples/s.png", "box": [1, 2, 10, 12],
                                                  "correction": "oak_planks", "note": "n"}]}))
    (step,) = demo.public_steps()
    assert step["screenshot_id"] == hashlib.sha256(buf.getvalue()).hexdigest()[:16] and step["box"] == [1, 2, 10, 12]
    demo.SCRIPT.write_text(json.dumps({"steps": [{"screenshot": "samples/missing.png", "box": [1, 2, 3, 4]}]}))
    with pytest.raises(ValueError):
        demo.load()
    assert "error" in demo.public_steps()[0]
    demo.screenshot_id.cache_clear()
