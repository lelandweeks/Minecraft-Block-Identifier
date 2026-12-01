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


def test_real_default_rule_within_one_box_takes_the_cheaper():
    from eval import run_real
    summ = {"F|claude-opus-5-5|light=auto": {"n_exact": 12, "cost_per_box": 0.028},
            "F|claude-sonnet-5-5|light=auto": {"n_exact": 11, "cost_per_box": 0.011},
            "H|claude-haiku-5-5|light=auto": {"n_exact": 10, "cost_per_box": 0.0003}}
    r = run_real.default_rule(summ)
    assert r["winner"] == "F|claude-sonnet-5-5|light=auto" and r["best_method"] == "F|claude-opus-5-5|light=auto"
