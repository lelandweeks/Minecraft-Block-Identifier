from app.model3d import spec as S
from app.model3d import view as V


def part(name, guess=None, evidence=True, frm=(0, 0, 0), to=(0, 0, 0), block="stone"):
    ev = [{"screenshot": 1, "box": [0, 0, 50, 50], "block": [1, 1, 9, 9]}] if evidence else []
    return {"name": name, "block_id": block, "shape": {"kind": "box", "from": list(frm), "to": list(to)},
            "evidence": ev, "guess": guess}


def g(top, fallback, source="identify", state="check"):
    return {"source": source, "block_id": top[0], "fallback_block_id": fallback, "state": state,
            "top3": [{"block_id": b, "confidence": 0.5} for b in top], "score": 0.5, "screenshot": 1, "box": [1, 1, 9, 9]}


def model(*parts):
    sp, _ = S.validate({"screenshots": ["a"], "parts": list(parts)})
    return V.page_model(sp, ["k1"])


def test_states_follow_the_rule():
    m = model(part("agree", g(["stone_bricks", "stone", "cobblestone"], "stone_bricks")),
              part("same material", g(["stone_brick_slab", "stone"], "stone_bricks"), frm=(1, 0, 0), to=(1, 0, 0)),
              part("different material", g(["oak_planks"], "spruce_planks"), frm=(2, 0, 0), to=(2, 0, 0)),
              part("fallback only", g(["spruce_planks"], "spruce_planks", source="reconstruction (fallback)"),
                   frm=(3, 0, 0), to=(3, 0, 0)),
              part("dark", g(["stone"], "stone", state="unsure"), frm=(4, 0, 0), to=(4, 0, 0)),
              part("hidden", None, evidence=False, frm=(5, 0, 0), to=(5, 0, 0)))
    st = {p["name"]: p["state"] for p in m["parts"]}
    assert not V.AGREE_LIKELY   # 9 of 12 and 4 of 5: under the 85% bar
    assert st == {"agree": "check", "same material": "check", "different material": "unsure",
                  "fallback only": "unsure", "dark": "unsure", "hidden": "unknown"}


def test_whole_build_guess_is_a_fourth_option_only_when_missing():
    m = model(part("a", g(["oak_planks", "spruce_planks", "birch_planks"], "jungle_planks")),
              part("b", g(["oak_planks", "spruce_planks", "birch_planks"], "spruce_planks"), frm=(1, 0, 0), to=(1, 0, 0)))
    a, b = m["parts"]
    assert [o["block_id"] for o in a["options"]] == ["oak_planks", "spruce_planks", "birch_planks", "jungle_planks"]
    assert a["options"][3]["label"] == "from the whole-build view"
    assert len(b["options"]) == 3 and all(o["source"] == "identify" for o in b["options"])


def test_unknown_part_has_no_options_and_large_parts_flagged():
    m = model(part("wall", g(["stone"], "stone"), to=(6, 6, 0)), part("hidden", None, evidence=False, frm=(0, 0, 2), to=(0, 0, 2)))
    wall, hidden = m["parts"]
    assert wall["blocks"] == 49 and wall["many"] and hidden["options"] == [] and not hidden["many"]
    assert m["caption"] == V.CAPTION and len(m["voxels"]) == 50


def test_projected_cost_is_positive():
    assert V.projected_usd(5) > V.projected_usd(1) > 0


def test_saved_build_matches_without_the_screenshot_sent_by_mistake(monkeypatch):
    sp, _ = S.validate({"screenshots": ["a", "b", "IMG"], "parts": [part("wall", g(["stone"], "stone"))]})
    V._saved.cache_clear()
    monkeypatch.setattr(V, "saved_builds", lambda: ["crimson"])
    monkeypatch.setattr(V, "_saved", lambda b: (sp, ["ka", "kb", "kimg"], frozenset({3})))
    assert V.match_saved(["kb", "ka", "other"]) == "crimson"     # order and extra screenshots do not matter
    assert V.match_saved(["ka"]) is None                         # every screenshot of the build is needed
    monkeypatch.setattr(V, "_saved", lambda b: (sp, ["ka", "kb", "kimg"], frozenset()))
    assert V.match_saved(["ka", "kb"]) is None                   # unless it was sent by mistake
