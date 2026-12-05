"""Save and reopen (item 1 of PR #12): a project with a corrected marker and a corrected 3D model part comes back
whole after Save project, a page reload and Open project: both corrections, the model, the states, the "to check"
count and the inventory.

The real case is samples/projects/cherry_house (git-ignored, so the tests skip where it is absent). It is copied to a
temporary folder (PROJECTS_DIR) and never changed. The browser test needs Playwright and Google Chrome; it starts the
app with an empty ledger and a $0 cap, so no model call can be made.
"""
import json
import shutil

import pytest

from tests.browser_util import CHERRY, app_server, chrome, copy_cherry, needs_cherry, open_project


@pytest.fixture()
def projects_copy(tmp_path, monkeypatch):
    from app import projects
    d = tmp_path / "projects"
    shutil.copytree(CHERRY, d / "cherry_house")
    monkeypatch.setattr(projects, "PROJECTS_DIR", d)
    return d


@needs_cherry
def test_api_round_trip_keeps_every_field(projects_copy):
    """Save through /api/project/save (no screenshot bytes re-sent) and open through /api/project/<name>: the JSON comes
    back unchanged apart from the name and the save time, a marker correction and a part correction included."""
    from fastapi.testclient import TestClient

    from app import main
    original = (CHERRY / "project.json").read_bytes()
    p = json.loads(original)
    p["markers"][2]["fix"] = {"block_id": "oak_planks", "wrong": True}
    p["model3d"]["fixes"] = {"0": {"block_id": "cracked_stone_bricks", "wrong": True}}
    p["model3d"]["crops"] = {"0": p["confirmations"][0]["crop"]}
    p["inventory_source"] = "model"
    c = TestClient(main.app)
    r = c.post("/api/project/save", data={"name": "copy", "project": json.dumps(p)})
    assert r.status_code == 400   # the screenshots are not in the new folder yet: refused, nothing half-written
    for f in (projects_copy / "cherry_house").glob("*.png"):
        shutil.copy(f, projects_copy / f.name)
    files = [("shots", (f.name, f.read_bytes(), "image/png")) for f in sorted((projects_copy / "cherry_house").glob("*.png"))]
    r = c.post("/api/project/save", data={"name": "copy", "project": json.dumps(p)}, files=files)
    assert r.status_code == 200, r.text
    back = c.get("/api/project/copy").json()
    for k in ("name", "saved_at"):
        back.pop(k), p.pop(k, None)
    assert back == p
    assert (CHERRY / "project.json").read_bytes() == original   # the real project is untouched


@needs_cherry
def test_browser_save_reload_open(tmp_path):
    with app_server(copy_cherry(tmp_path), tmp_path) as url, chrome() as browser:
        before, after, errors = _flow(browser, url)
    assert not errors
    assert [m for m in after["markers"] if m["id"] == 3][0]["fix"] == {"block_id": "oak_planks", "wrong": True}
    assert after["model"]["fixes"]["0"]["wrong"] and after["model"]["states"][0] == "confirmed"
    assert any(c[1] == 0 for c in after["conf"])   # the part correction is a confirmed block (memory)
    before.pop("name"), after.pop("name")
    assert after == before


SNAP = """() => ({
  markers: markers.map((m) => ({ id: m.id, shot: m.shot, box: m.box, state: stateOf(m), fix: m.fix, block: blockOf(m) })),
  model: project.model ? { parts: project.model.data.parts.length, fixes: project.model.fixes,
                           states: project.model.data.parts.map((p, i) => partState(i)) } : null,
  flags: document.getElementById('flags').textContent, invSrc,
  inv: document.getElementById('inv').innerText, invHead: document.getElementById('invHead').innerText,
  conf: confirmations().map((c) => [c.block_id, c.part ?? null, c.marker ?? null]),
  name: project.name, shots: project.shots.length })"""


def _flow(browser, url):
    pg = browser.new_page(viewport={"width": 1280, "height": 800})
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("dialog", lambda d: d.accept("cherry_e2e") if d.type == "prompt" else d.accept())

    pg.goto(url)
    pg.wait_for_timeout(500)
    open_project(pg, "cherry_house")
    pg.evaluate("select(3)")                       # correct a marker: type another block
    pg.fill("#pickId", "oak_planks")
    pg.click("#pickGo")
    pg.click('#tabs button[data-tab="model"]')     # correct a 3D part: its second guess
    pg.evaluate("selectPart(0)")
    pg.wait_for_function("project.model.crops[0]", timeout=10000)
    pg.click("#detail button.row >> nth=1")
    pg.click('#invSrc button[data-src="model"]')
    before = pg.evaluate(SNAP)
    pg.click("#saveProj")
    pg.wait_for_function("!project.dirty && project.name === 'cherry_e2e'", timeout=20000)
    pg.reload()
    pg.wait_for_timeout(500)
    open_project(pg, "cherry_e2e")
    after = pg.evaluate(SNAP)
    return before, after, errors
