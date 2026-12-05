"""Save and reopen (item 1 of PR #12): a project with a corrected marker and a corrected 3D model part comes back
whole after Save project, a page reload and Open project: both corrections, the model, the states, the "to check"
count and the inventory.

The real case is samples/projects/cherry_house (git-ignored, so the tests skip where it is absent). It is copied to a
temporary folder (PROJECTS_DIR) and never changed. The browser test needs Playwright and Google Chrome; it starts the
app with an empty ledger and a $0 cap, so no model call can be made.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

from app.config import REPO_ROOT

CHERRY = REPO_ROOT / "samples" / "projects" / "cherry_house"
needs_cherry = pytest.mark.skipif(not (CHERRY / "project.json").is_file(), reason="samples/projects/cherry_house absent")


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


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@needs_cherry
def test_browser_save_reload_open(projects_copy, tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    port = _free_port()
    env = {**os.environ, "PROJECTS_DIR": str(projects_copy), "APP_LEDGER": str(tmp_path / "ledger.json"),
           "APP_CEILING_USD": "0", "APP_DEMO": "0", "ANTHROPIC_BASE_URL": "http://127.0.0.1:9"}
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)], cwd=REPO_ROOT,
                           env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(120):
            try:
                urllib.request.urlopen(url + "/api/projects", timeout=1)
                break
            except OSError:
                time.sleep(0.5)
        else:
            pytest.fail("the app did not start")
        try:
            pw = sync_api.sync_playwright().start()
            browser = pw.chromium.launch(channel="chrome", args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:   # no Chrome on this machine
            pytest.skip(f"no browser: {e}")
        try:
            before, after, errors = _flow(browser, url)
        finally:
            browser.close()
            pw.stop()
    finally:
        srv.terminate()
        srv.wait(10)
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

    def open_project(name):
        pg.click("#openProj")
        pg.click(f'.plist button.row[data-name="{name}"]')
        pg.wait_for_function("project.shots.length > 0 && markers.length > 0", timeout=20000)

    pg.goto(url)
    pg.wait_for_timeout(500)
    open_project("cherry_house")
    assert pg.inner_text("#error") == ""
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
    open_project("cherry_e2e")
    assert pg.inner_text("#error") == ""
    after = pg.evaluate(SNAP)
    return before, after, errors
