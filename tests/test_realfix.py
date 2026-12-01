import json

import pytest

from app import realfix


@pytest.fixture
def samples(tmp_path, monkeypatch):
    monkeypatch.setattr(realfix, "SAMPLES_DIR", tmp_path / "samples")
    monkeypatch.setattr(realfix, "REPO_ROOT", tmp_path)
    return tmp_path


def test_label_save_and_reload(samples):
    r = realfix.store_screenshot(b"png-bytes", "Crimson Hearth 01.png", (800, 600))
    assert r["name"] == "Crimson_Hearth_01" and r["screenshot"] == "samples/real_Crimson_Hearth_01.png" and r["boxes"] == []
    out = realfix.save({"name": r["name"], "screenshot": r["screenshot"], "image_size": [800, 600],
                        "boxes": [{"id": 1, "box": [10, 10, 60, 60], "block_id": "minecraft:crimson_planks"},
                                  {"id": 2, "box": [100, 10, 150, 60], "block_id": "nether_brick_stairs"}]})
    assert out["n_boxes"] == 2
    fx = json.loads((samples / out["path"]).read_text())
    assert fx["kind"] == "real_build"
    assert fx["boxes"][1] | {} == {"id": 2, "box": [100, 10, 150, 60], "block_id": "nether_brick_stairs",
                                   "material": "nether_bricks", "shape": "stairs"}
    assert realfix.store_screenshot(b"png-bytes", "Crimson Hearth 01.png", (800, 600))["boxes"] == fx["boxes"]
    assert [f["name"] for f in realfix.load_all()] == ["Crimson_Hearth_01"]


def test_a_different_picture_with_the_same_name_gets_its_own_fixture(samples):
    a = realfix.store_screenshot(b"one", "shot.png", (10, 10))
    b = realfix.store_screenshot(b"two", "shot.png", (10, 10))
    assert a["name"] != b["name"] and b["name"].startswith("shot_")


def test_bad_labels_are_refused(samples):
    r = realfix.store_screenshot(b"x", "s.png", (100, 100))
    base = {"name": r["name"], "screenshot": r["screenshot"], "image_size": [100, 100]}
    with pytest.raises(ValueError, match="unknown block"):
        realfix.save({**base, "boxes": [{"box": [0, 0, 50, 50], "block_id": "not_a_block"}]})
    with pytest.raises(ValueError, match="smaller than 4"):
        realfix.save({**base, "boxes": [{"box": [0, 0, 2, 50], "block_id": "stone"}]})
    with pytest.raises(ValueError):
        realfix.save({**base, "name": "../escape"})


def test_real_cal_box_prefers_a_cobblestone_cube_then_any_cobblestone_then_andesite():
    from eval import run_real
    t = lambda f, i, mat, shape: {"fixture": f, "id": i, "box": [0, 0, 9, 9], "truth": mat, "material": mat,  # noqa: E731
                                  "shape": shape, "screenshot": ""}
    ts = [t("a", 1, "andesite", "cube"), t("a", 2, "cobblestone", "stairs"), t("a", 3, "cobblestone", "cube"),
          t("b", 1, "andesite", "stairs"), t("b", 2, "cobblestone", "stairs"), t("c", 1, "stone", "cube")]
    cb = run_real.cal_boxes(ts)
    assert cb["a"]["id"] == 3 and cb["b"]["id"] == 2 and "c" not in cb
    scored = run_real.cal_scored(ts)
    assert len(scored) == 3 and all(x["fixture"] in ("a", "b") for x in scored)


def test_real_default_rule_within_one_box_takes_the_cheaper_under_the_cost_limit():
    from eval import report_real
    cands = {"opus": {"n_exact": 13, "cost_per_box": 0.30}, "fable": {"n_exact": 12, "cost_per_box": 0.08},
             "sonnet": {"n_exact": 11, "cost_per_box": 0.011}, "haiku": {"n_exact": 5, "cost_per_box": 0.0005}}
    r = report_real.default_rule(cands)
    assert r["best_exact"] == 12 and r["winner"] == "sonnet" and r["excluded_over_cost"] == ["opus"]


def test_real_cond_keys_name_only_settings_that_differ():
    from eval import run_real
    assert run_real.cond_key("F", "claude-sonnet-5-5") == "F|claude-sonnet-5-5|light=auto"     # the PR #4 key
    k = run_real.cond_key("F", "claude-opus-5-5", eff="high", pal=1, s=2)
    assert k == "F|claude-opus-5-5|light=auto|eff=high|pal=1|s=2"
    c = run_real.parse_key(k)
    assert c["eff"] == "high" and c["pal"] == 1 and c["opt"] == 13 and c["s"] == 2
