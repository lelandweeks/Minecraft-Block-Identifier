"""Saved projects (app/projects.py): written only under samples/projects/<name>/, names and keys checked."""
import pytest

from app import projects


@pytest.fixture()
def tmp_projects(tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "PROJECTS_DIR", tmp_path / "projects")
    return tmp_path / "projects"


def test_save_list_load_roundtrip(tmp_projects):
    proj = {"screenshots": [{"key": "abc123", "name": "a.png"}], "markers": [],
            "confirmations": [{"block_id": "oak_planks", "crop": "data:image/png;base64,xx", "screenshot": "a.png"}]}
    out = projects.save("My build!", proj, [("abc123", "image/png", b"\x89PNG")])
    assert out["name"] == "My_build" and out["confirmed"] == 1
    assert (tmp_projects / "My_build" / "abc123.png").read_bytes() == b"\x89PNG"
    assert projects.list_all()[0]["name"] == "My_build"
    assert projects.load("My_build")["confirmations"][0]["block_id"] == "oak_planks"
    assert projects.shot_path("My_build", "abc123").name == "abc123.png"


def test_removed_screenshot_is_deleted_and_missing_one_refused(tmp_projects):
    projects.save("p", {"screenshots": [{"key": "a1"}, {"key": "b2"}]},
                  [("a1", "image/png", b"1"), ("b2", "image/jpeg", b"2")])
    projects.save("p", {"screenshots": [{"key": "a1"}]}, [])
    assert not list((tmp_projects / "p").glob("b2.*"))
    with pytest.raises(ValueError):
        projects.save("p", {"screenshots": [{"key": "zz9"}]}, [])


@pytest.mark.parametrize("name,key", [("../x", "a1"), ("ok", "../../etc"), ("ok", "a.b")])
def test_paths_cannot_escape(tmp_projects, name, key):
    with pytest.raises(ValueError):
        projects.shot_path(name, key)


def test_share_correction_writes_only_ids_and_crop(tmp_path, monkeypatch):
    import base64
    import io
    import json

    from fastapi.testclient import TestClient
    from PIL import Image

    from app import main
    monkeypatch.setattr(main, "SHARED", tmp_path / "shared_corrections.jsonl")
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (1, 2, 3)).save(buf, "PNG")
    crop = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    c = TestClient(main.app)
    r = c.post("/api/share_correction", json={"block_id": "pale_oak_trapdoor", "crop": crop,
                                              "screenshot": "secret.png", "project": "mine"})
    assert r.status_code == 200
    rows = [json.loads(x) for x in (tmp_path / "shared_corrections.jsonl").read_text().splitlines()]
    assert rows == [{"block_id": "pale_oak_trapdoor", "crop": crop}]
    assert c.post("/api/share_correction", json={"block_id": "nope", "crop": crop}).status_code == 400
