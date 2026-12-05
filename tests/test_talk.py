"""The presentation page (/talk): its text file, its routes, and (with Chrome) that every slide's text fits."""
import json
import re

import pytest
from fastapi import HTTPException

from app.config import REPO_ROOT

DECK = json.loads((REPO_ROOT / "app" / "static" / "talk.json").read_text())
SLIDES = DECK["slides"]
COUNT = re.compile(r"(\d+)\s+of\s+(\d+)")


def body_words(s: dict) -> int:
    """Words on a slide besides its heading, its numbers and the sources in brackets."""
    sc = s.get("scene") or {}
    texts = [ln["text"] for ln in s.get("lines", [])]
    texts += [(s.get("caption") or {}).get("text", ""), s.get("credit", ""), s.get("footer", "")]
    texts += list((sc.get("labels") or {}).values())
    texts += [n for row in sc.get("rows", []) for n in row]
    for g in sc.get("groups", []):
        texts += [g.get("note", "")] + [f'{b["label"]} {b["value"]}' for b in g["bars"]]
    return sum(1 for w in " ".join(texts).split() if re.search(r"[A-Za-z]", w))


def test_ten_slides_each_with_notes():
    assert len(SLIDES) == 10
    assert all(s.get("heading") and s.get("notes") for s in SLIDES)


def test_at_most_30_words_per_slide():
    assert {s["id"]: body_words(s) for s in SLIDES if body_words(s) > 30} == {}


def test_bars_and_grids_can_be_drawn_from_the_text():
    for s in SLIDES:
        sc = s.get("scene") or {}
        for g in sc.get("groups", []):
            for b in g["bars"]:
                m = COUNT.search(b["value"])
                assert m and int(m[1]) <= int(m[2]), b
        if sc.get("type") == "counts":
            assert any(COUNT.search(ln["text"]) for ln in s["lines"]), s["id"]


def test_steps_have_no_gaps():
    for s in SLIDES:
        sc = s.get("scene") or {}
        steps = {ln.get("step", k + 1) for k, ln in enumerate(s.get("lines", []))}
        steps |= {(s.get("caption") or {}).get("step", 0), sc.get("names_step", 0), sc.get("candidates_step", 0),
                  sc.get("step", 0)} | {g.get("step", 1) for g in sc.get("groups", [])}
        assert steps | {0} == set(range(max(steps) + 1)), s["id"]


def test_model_route_is_404_without_a_saved_model(monkeypatch):
    from app import main
    from app.model3d import view
    monkeypatch.setattr(view, "saved_builds", lambda: [])
    with pytest.raises(HTTPException) as e:
        main.talk_model("crimson")
    assert e.value.status_code == 404
    with pytest.raises(HTTPException):
        main.talk_model("../x")
    assert str(main.talk_page().path).endswith("talk.html") and str(main.talk_notes_page().path).endswith("talk_notes.html")


def test_text_fits_at_both_sizes(tmp_path):
    from tests.browser_util import app_server, chrome
    from tests.talk_shots import run
    try:
        from app import assets
        assets.block_ids()
    except Exception as e:   # the app cannot start without the local asset folders
        pytest.skip(f"no local assets: {e}")
    with app_server(tmp_path / "projects", tmp_path) as url, chrome() as browser:
        assert run(browser, url, out=None) == []
