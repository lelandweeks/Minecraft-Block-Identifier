"""Corrections library (app/library.py, item 4 of PR #12): filled only by Save project with the sharing switch on,
one project's entries replaced on a new save, used only for other projects, after the project's own confirmed
blocks, marked "in another build", deletable one by one or all at once. Temporary folders only."""
import asyncio
import io
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import library, main, memory, pipeline, projects
from tests.test_memory import FakeClient, tex


@pytest.fixture()
def dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(library, "LIB_DIR", tmp_path / "library")
    library._loaded.clear()
    return tmp_path


def shot_png() -> bytes:
    img = Image.new("RGB", (200, 200), (90, 90, 90))
    img.paste(tex("stone", 60), (20, 20))
    img.paste(tex("oak_planks", 60), (120, 120))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def project(confs):
    return {"screenshots": [{"key": "abc123", "name": "a.png", "correction": None}], "markers": [],
            "confirmations": [{"block_id": b, "shot": "abc123", "box": box, "crop": ""} for b, box in confs]}


def save(c, name, proj, share):
    return c.post("/api/project/save", data={"name": name, "project": json.dumps(proj), "share": "1" if share else ""},
                  files=[("shots", ("abc123.png", shot_png(), "image/png"))])


def test_library_only_with_switch_and_replaced_per_project(dirs):
    c = TestClient(main.app)
    assert save(c, "house", project([("stone", [20, 20, 80, 80])]), share=False).status_code == 200
    assert c.get("/api/library").json()["entries"] == []                       # switch off: nothing added
    r = save(c, "house", project([("stone", [20, 20, 80, 80]), ("oak_planks", [120, 120, 180, 180])]), share=True)
    assert r.json()["library"] == {"added": 2, "total": 2}
    r = save(c, "house", project([("stone", [20, 20, 80, 80])]), share=True)    # saved again: replaced, not added
    assert r.json()["library"] == {"added": 1, "total": 1}
    save(c, "barn", project([("oak_planks", [120, 120, 180, 180])]), share=True)
    lib = c.get("/api/library").json()
    assert sorted((e["block_id"], e["source"]) for e in lib["entries"]) == [("oak_planks", "barn"), ("stone", "house")]
    assert set(lib["entries"][0]) == {"id", "block_id", "source", "added_at"}  # block ID, crop (by id), source project
    eid = lib["entries"][0]["id"]
    assert c.get(f"/api/library/{eid}.png").headers["content-type"] == "image/png"
    assert [x.block_id for x in library.confirmed(exclude_source="house")] == ["oak_planks"]   # never its own
    assert all(x.other_build for x in library.confirmed())
    assert c.delete(f"/api/library/{eid}").json() == {"left": 1}
    assert c.delete("/api/library/nope").status_code == 404
    assert c.delete("/api/library").json() == {"deleted": 1}
    assert c.get("/api/library").json()["entries"] == [] and not list((dirs / "library").glob("*.png"))


def test_library_examples_come_after_own_and_are_marked():
    own = memory.Confirmed("stone", tex("stone"))
    other = [memory.Confirmed("andesite", tex("andesite"), "library:barn", other_build=True),
             memory.Confirmed("stone", tex("stone"), "library:barn", other_build=True)]
    target = memory.colour_feature(tex("stone", 60))
    ex = memory.choose_examples([*other, own], target, n=2)
    assert [(c.block_id, c.other_build) for c in ex] == [("stone", False), ("stone", True)]
    calls = FakeClient()
    shot = Image.new("RGB", (200, 200), (90, 90, 90))
    shot.paste(tex("stone", 60), (70, 70))
    res, _ = asyncio.run(pipeline.identify_box(calls, shot, [70, 70, 130, 130], "F", "medium", model="claude-fable-5-2",
                                               memory=[own, *other], memory_gate=None))
    assert "Confirmed by the builder in another build: andesite" in calls.calls[0]
    assert "in another build of theirs where marked" in calls.calls[0]
    assert res["memory"]["examples_other_build"] == ["stone", "andesite"]
    own_only = FakeClient()
    asyncio.run(pipeline.identify_box(own_only, shot, [70, 70, 130, 130], "F", "medium", model="claude-fable-5-2",
                                      memory=[own], memory_gate=None))
    assert "another build" not in own_only.calls[0]                              # wording unchanged without them


@pytest.mark.skipif(not (__import__("tests.browser_util").browser_util.CHERRY / "project.json").is_file(),
                    reason="samples/projects/cherry_house absent")
def test_browser_library_panel(tmp_path):
    import os

    from tests.browser_util import app_server, chrome, copy_cherry, open_project
    sent = []

    def handle(route):
        sent.append(route.request.post_data_buffer.decode("latin-1"))
        route.abort()

    with app_server(copy_cherry(tmp_path), tmp_path, LIBRARY_DIR=str(tmp_path / "library")) as url, chrome() as browser:
        pg = browser.new_page(viewport={"width": 1280, "height": 800})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("dialog", lambda d: d.accept("cherry_lib") if d.type == "prompt" else d.accept())
        pg.route("**/api/identify_box", handle)
        pg.goto(url)
        assert not pg.is_checked("#shareToggle")                                  # off by default
        open_project(pg, "cherry_house")
        pg.click("#saveProj")
        pg.wait_for_function("!project.dirty", timeout=20000)
        assert not list((tmp_path / "library").glob("*.png"))                     # switch off: nothing in the library
        pg.check("#shareToggle")
        pg.click("#saveProj")
        pg.wait_for_function("lib.entries.length === 11", timeout=20000)
        assert "11 confirmed blocks put in the library" in pg.inner_text("#projInfo")
        pg.click("#libSum")
        assert "Library: 11 confirmed blocks from 1 project" in pg.inner_text("#libSum")
        if os.environ.get("SHOT_DIR"):
            pg.evaluate("document.getElementById('panel').scrollTop = 1e6")
            pg.screenshot(path=os.path.join(os.environ["SHOT_DIR"], "library_1280.png"))
        pg.click("#libBody button[data-del] >> nth=0")
        pg.wait_for_function("lib.entries.length === 10", timeout=10000)
        pg.evaluate("identify([10, 10, 60, 60], 'box')")                          # a new box: sends the library flag
        pg.wait_for_function("markers.some((m) => m.state === 'error')", timeout=10000)
        pg.reload()
        assert pg.is_checked("#shareToggle")                                      # remembered in this browser
        pg.wait_for_function("lib.entries.length === 10", timeout=10000)
        pg.click("#libSum")
        pg.click("#libDelAll")
        pg.wait_for_function("lib.entries.length === 0", timeout=10000)
    assert not errors
    assert sent and 'name="library"\r\n\r\n1' in sent[0] and 'name="project"\r\n\r\ncherry_lib' in sent[0]
