from app.verify import candidate_set


def test_candidate_set_dedupes_caps_and_keeps_model_guesses():
    lk = ["stone", "andesite", "tuff", "gravel", "diorite", "granite", "cobblestone", "deepslate",
          "calcite", "dirt"]
    assert candidate_set(lk, ["stone", "tuff", "smooth_stone"]) == lk + ["smooth_stone"]
    out = candidate_set(lk, ["bricks", "oak_planks", "red_wool"])
    assert len(out) == 12 and out[-3:] == ["bricks", "oak_planks", "red_wool"] and "dirt" not in out
    assert candidate_set(lk, ["not_a_block_zz"]) == lk
