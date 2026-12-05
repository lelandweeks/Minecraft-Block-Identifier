"""Re-check with my corrections (item 2 of PR #12).

Server: a 3D part's new state follows the 3D model's rule; the cost estimate uses the measured memory run.
Browser (samples/projects/cherry_house copy, /api/identify_box stubbed, so no model call): the button counts every
unconfirmed marker and part; only those are sent; the memory holds the marker and the 3D part corrections; confirmed
blocks are untouched; the changed ones are listed with old and new answer; the old answer is viewable and survives
Save project and Open project.
"""
import json
import os

from app import recheck
from app.main import part_recheck
from tests.browser_util import app_server, chrome, copy_cherry, needs_cherry, open_project


def test_cost_estimate_uses_measured_memory_run():
    assert 0.03 < recheck.run_usd() < 0.06
    assert recheck.estimate(2, 5, 3) == round((2 * 3 + 5) * recheck.run_usd(), 2)


def _res(block, luma=120.0, conf=0.5):
    mat = block.removesuffix("_slab")
    return {"block_id": block, "block_luma": luma, "agreement": 1, "votes": 1,
            "top3_blocks": [{"block_id": block, "confidence": conf}, {"block_id": "stone_bricks", "confidence": 0.1}],
            "material": mat}


def test_part_state_follows_the_3d_rule():
    same = part_recheck(_res("oak_planks"), "oak_planks")
    assert same["state"] == "check" and [o["block_id"] for o in same["options"]] == ["oak_planks", "stone_bricks"]
    other = part_recheck(_res("oak_planks"), "cherry_planks")         # whole-build view names another material
    assert other["state"] == "unsure" and other["options"][-1] == {"block_id": "cherry_planks", "source": "whole-build",
                                                                  "label": "from the whole-build view"}
    assert part_recheck(_res("oak_planks", luma=5.0), "oak_planks")["state"] == "unsure"   # too dark
    assert part_recheck(_res("oak_planks"), None)["state"] == "check"



@needs_cherry
def test_browser_recheck(tmp_path):
    sent = []

    def handle(route):
        body = route.request.post_data_buffer.decode("latin-1")
        part = 'name="whole_build"' in body
        mem = body.split('name="memory"\r\n\r\n', 1)[1].split("\r\n--", 1)[0] if 'name="memory"' in body else "[]"
        box = body.split('name="box"\r\n\r\n', 1)[1].split("\r\n--", 1)[0]
        sent.append({"part": part, "memory": json.loads(mem), "box": json.loads(box)})
        new = "oak_planks" if len(sent) % 2 else "spruce_planks"
        res = {"method": "F", "block_id": new, "material": new, "shape": "cube", "shape_confidence": 0.9,
               "materials_top3": [{"material": new, "confidence": 0.9}], "votes": 1 if part else 3,
               "agreement": 1 if part else 3, "block_luma": 120, "unsure": False, "unsure_reasons": [],
               "top3_blocks": [{"block_id": new, "confidence": 0.81}], "memory": None,
               "app_spend": {"usd": 0, "cap_usd": 100, "calls": 0, "cap_reached": False}}
        if part:
            res["part"] = {"options": [{"block_id": new, "source": "identify", "label": ""}], "state": "check",
                           "score": 0.81, "whole_build": None}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(res))

    with app_server(copy_cherry(tmp_path), tmp_path, APP_CEILING_USD="100") as url, chrome() as browser:
        pg = browser.new_page(viewport={"width": 1280, "height": 800})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("dialog", lambda d: d.accept("cherry_rc") if d.type == "prompt" else d.accept())
        pg.route("**/api/identify_box", handle)
        pg.goto(url)
        open_project(pg, "cherry_house")
        pg.evaluate("cfg.recheck_run_usd = 0.05")
        pg.evaluate("select(5)")
        pg.click("#undoPick")                                       # marker 5 is no longer confirmed
        pg.click('#tabs button[data-tab="model"]')
        pg.evaluate("selectPart(0)")
        pg.wait_for_function("project.model.crops[0]", timeout=10000)
        pg.click("#detail button.row >> nth=1")                     # correct part 0
        before = pg.evaluate("""() => ({ conf: markers.filter((m) => m.fix).map((m) => [m.id, JSON.stringify(m.result), m.fix.block_id]),
                                         part0: project.model.data.parts[0].options, n: confirmations().length })""")
        label = pg.inner_text("#recheckGo")
        assert "(80 boxes, about $" in label                        # 1 marker + 79 parts
        assert f"${(1 * 3 + 79) * 0.05:.2f}" in label
        pg.click("#recheckGo")
        pg.wait_for_function("recheck && !recheck.running", timeout=60000)
        after = pg.evaluate("""() => ({ conf: markers.filter((m) => m.fix).map((m) => [m.id, JSON.stringify(m.result), m.fix.block_id]),
                                        part0: project.model.data.parts[0].options, changed: recheck.changed,
                                        m5: { hist: markers.find((m) => m.id === 5).history.length, now: finalId(markers.find((m) => m.id === 5).result) },
                                        p1hist: project.model.data.parts[1].history.length, list: document.getElementById('chlist').innerText })""")
        if os.environ.get("SHOT_DIR"):   # for looking at the page by eye
            pg.click('#tabs button[data-tab="shots"]')
            pg.evaluate("selected = null; renderAll()")
            pg.screenshot(path=os.path.join(os.environ["SHOT_DIR"], "recheck_1280.png"))
        pg.evaluate("select(5)")
        if os.environ.get("SHOT_DIR"):
            pg.evaluate("document.querySelector('details.before').open = true")
            pg.screenshot(path=os.path.join(os.environ["SHOT_DIR"], "recheck_before_1280.png"))
        before_text = pg.inner_text("details.before summary")
        pg.click("#saveProj")
        pg.wait_for_function("!project.dirty && project.name === 'cherry_rc'", timeout=20000)
        pg.reload()
        open_project(pg, "cherry_rc")
        reopened = pg.evaluate("""() => ({ m5: markers.find((m) => m.id === 5).history.length,
                                           p1: project.model.data.parts[1].history.length, changed: recheck && recheck.changed.length })""")
    assert not errors
    assert len(sent) == 80 and sum(s["part"] for s in sent) == 79
    assert all(len(s["memory"]) == before["n"] == 11 for s in sent)                   # 10 markers + 1 part correction
    assert any(m["box"] == [520, 830, 560, 850] for m in sent[0]["memory"])           # the part's evidence box
    assert after["conf"] == before["conf"] and after["part0"] == before["part0"]      # confirmed blocks untouched
    assert after["m5"]["hist"] == 1 and after["p1hist"] == 1
    assert len(after["changed"]) >= 1 and "→" in after["list"]
    assert before_text.startswith("Before the re-check:")
    assert reopened == {"m5": 1, "p1": 1, "changed": len(after["changed"])}
