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
    texts += sc.get("candidates", []) + [st["label"] for st in sc.get("states", [])]
    o = sc.get("original") or {}   # the model with the real build beside it: its labels replace the caption
    texts += [o.get("label", ""), o.get("model_label", ""), o.get("note", "")] if o else [sc.get("caption", "")]
    texts += [b.get("label", "") for ln in s.get("lines", []) for b in ln.get("bars", [])]
    for g in sc.get("groups", []):
        texts += [g.get("note", "")] + [f'{b["label"]} {b["value"]}' for b in g["bars"]]
    return sum(1 for w in " ".join(texts).split() if re.search(r"[A-Za-z]", w))


def test_ten_slides_each_with_notes():
    assert len(SLIDES) == 10
    assert all(s.get("heading") and s.get("notes") for s in SLIDES)


# Over 30 on request (5 Dec 2026): "before"/"after" on two rows of bars, the model caption under the 3D model, and
# the labels under the real build and the model beside it.
OVER_30 = {"labeling": 34, "limits": 41}


def test_at_most_30_words_per_slide():
    assert {s["id"]: body_words(s) for s in SLIDES if body_words(s) > 30} == OVER_30


def test_model_caption_on_first_and_last_slide():
    caption = "3D model the tool built from 7 screenshots. The roof block is wrong."
    assert [s["id"] for s in SLIDES if (s.get("scene") or {}).get("caption") == caption] == ["title", "limits"]
    assert "WBuilds" in SLIDES[0]["credit"] and "WBuilds" in SLIDES[-1]["footer"]


def test_states_use_the_app_outlines():
    for s in SLIDES:
        for st in (s.get("scene") or {}).get("states", []):
            assert st["state"] in ("likely", "check", "unsure"), s["id"]


def test_bars_and_grids_can_be_drawn_from_the_text():
    for s in SLIDES:
        sc = s.get("scene") or {}
        for g in sc.get("groups", []):
            for b in g["bars"]:
                m = COUNT.search(b["value"])
                assert m and int(m[1]) <= int(m[2]), b
        if sc.get("type") == "counts":
            for ln in s["lines"]:   # a line's own bars, else the count in its text
                for v in [b["value"] for b in ln.get("bars", [])] or [ln["text"]]:
                    m = COUNT.search(v)
                    assert m and int(m[1]) <= int(m[2]), (s["id"], v)


def test_steps_have_no_gaps():
    for s in SLIDES:
        sc = s.get("scene") or {}
        steps = {ln.get("step", k + 1) for k, ln in enumerate(s.get("lines", []))}
        steps |= {(s.get("caption") or {}).get("step", 0), sc.get("names_step", 0), sc.get("candidates_step", 0),
                  sc.get("states_step", 0),
                  sc.get("step", 0)} | {g.get("step", 1) for g in sc.get("groups", [])}
        assert steps | {0} == set(range(max(steps) + 1)), s["id"]


def test_background_is_one_setting():
    assert re.fullmatch(r"#[0-9a-fA-F]{6}", DECK["background"])


def test_backdrop_level_per_slide():
    # full: sky, mountains, clouds, terrain; light: mountains at half opacity; minimal: gradient and far mountains
    levels = {i + 1: s.get("backdrop") for i, s in enumerate(SLIDES)}
    assert levels == {1: "full", 2: "light", 3: "light", 4: "light", 5: "full",
                      6: "minimal", 7: "minimal", 8: "minimal", 9: "light", 10: "full"}


def test_demo_slide_shows_the_backdrop_not_drifting_blocks():
    demo = SLIDES[4]
    assert demo["heading"] == "Demo" and not demo.get("scene") and demo["backdrop"] == "full"


def test_original_build_beside_the_model_on_first_and_last_slide():
    for s in (SLIDES[0], SLIDES[-1]):
        o = s["scene"]["original"]
        assert o["label"] == "The original build, by WBuilds"
        assert o["model_label"] == "What the tool built from 7 screenshots" and o["note"] == "The roof block is wrong."
        assert o["image"].startswith("samples/") and len(o["frame"]) == 3 and len(o["model"]) == 3
        assert s["scene"]["pause"] == 3
    big, small = SLIDES[0]["scene"]["original"], SLIDES[-1]["scene"]["original"]
    assert small["frame"][2] < big["frame"][2] and small["model"][2] < big["model"][2]   # smaller on slide 10


def test_original_route_serves_only_what_talk_json_names():
    from app import main
    for slide_id in ("problem", "../title", "nope"):   # no screenshot named, or no such slide
        with pytest.raises(HTTPException) as e:
            main.talk_original(slide_id)
        assert e.value.status_code == 404
    path = main.REPO_ROOT / SLIDES[0]["scene"]["original"]["image"]
    if path.is_file():
        assert str(main.talk_original("title").path) == str(path.resolve())
    else:   # not on this machine: 404, and the page shows the model alone
        with pytest.raises(HTTPException):
            main.talk_original("title")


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
