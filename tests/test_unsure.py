import json

from app.config import REPO_ROOT, settings
from app.verify import is_unsure_lookup


def test_rule_signals():
    top = [{"block_id": "stone", "confidence": 0.9}]
    assert not is_unsure_lookup(top, ("stone", 10.0), 0.55, 100.0)
    assert is_unsure_lookup(top, ("stone", 150.0), 0.55, 100.0)                  # far texture match
    assert is_unsure_lookup([{"block_id": "stone", "confidence": 0.4}], ("stone", 10.0), 0.55, 100.0)
    assert is_unsure_lookup(top, ("andesite", 10.0), 0.55, 100.0)                # disagreement
    # Same flat texture counts as agreement: the lookup cannot tell stairs from planks.
    assert not is_unsure_lookup([{"block_id": "oak_stairs", "confidence": 0.9}], ("oak_planks", 10.0), 0.55, 100.0)
    assert is_unsure_lookup([], ("stone", 10.0), 0.55, 100.0)


def test_config_defaults_match_tuned_values():
    u = json.loads((REPO_ROOT / "eval" / "results_de.json").read_text())["unsure_flag"]
    assert settings.unsure_threshold == u["E"]["conf_threshold"]
    assert round(settings.lookup_distance_threshold, 2) == round(u["E"]["dist_threshold"], 2)
    assert round(settings.lookup_distance_threshold_d, 2) == round(u["D"]["dist_threshold"], 2)
