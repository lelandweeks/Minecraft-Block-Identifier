"""Clicks (item 6 of PR #12): a single click on the screenshot identifies nothing and says "Drag a box around one
block."; a drag identifies. /api/identify_box is intercepted, so no model call is made."""
from tests.browser_util import app_server, chrome, copy_cherry, needs_cherry, open_project


@needs_cherry
def test_click_asks_for_a_box_and_drag_identifies(tmp_path):
    sent = []
    with app_server(copy_cherry(tmp_path), tmp_path) as url, chrome() as browser:
        pg = browser.new_page(viewport={"width": 1280, "height": 800})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.route("**/api/identify_box", lambda r: (sent.append(1), r.abort()))
        pg.goto(url)
        open_project(pg, "cherry_house")
        assert pg.evaluate("'click_crop_px' in cfg") is False and pg.query_selector("#size") is None
        n = pg.evaluate("markers.length")
        r = pg.query_selector("#overlay").bounding_box()
        pg.mouse.click(r["x"] + r["width"] * 0.3, r["y"] + r["height"] * 0.9)
        assert pg.inner_text("#hint") == "Drag a box around one block."
        assert pg.evaluate("markers.length") == n and not sent
        x, y = r["x"] + r["width"] * 0.3, r["y"] + r["height"] * 0.9
        pg.mouse.move(x, y)
        pg.mouse.down()
        pg.mouse.move(x + 30, y + 30, steps=5)
        pg.mouse.up()
        pg.wait_for_function(f"markers.length === {n + 1}", timeout=10000)
        pg.wait_for_timeout(300)
    assert not errors and sent
