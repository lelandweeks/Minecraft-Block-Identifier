import json

from app.config import REPO_ROOT, settings
from app.pipeline import MODELS, unsure_reasons_h3, unsure_rule


def test_config_matches_rules_tuned_in_pr4():
    tuned = json.loads((REPO_ROOT / "eval" / "unsure_v4.json").read_text())
    # The default (F with Sonnet since the real-build test) has a rule: PR #3's G rule, not retuned in PR #4.
    assert unsure_rule(settings.app_method, settings.app_model or MODELS[settings.app_method])
    for method, t in tuned.items():
        assert settings.unsure_fg[method] == t["rule"], method


def test_h3_reasons_depend_on_who_decided():
    rule = {"t_shape": 0.3, "t_gap": 0.1, "disagree": False, "t_material": 0.65}
    assert unsure_reasons_h3(0.9, 0.05, True, "stone", "stone", None, rule=rule)[0].startswith("the texture lookup's top two")
    assert unsure_reasons_h3(0.9, 0.05, False, "stone", "andesite", 0.9, rule=rule) == []
    assert unsure_reasons_h3(0.9, 0.5, False, "stone", "andesite", 0.5, rule=rule)[0].startswith("low material confidence")
