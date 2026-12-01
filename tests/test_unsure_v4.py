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


def test_real_rules_match_eval_unsure_real():
    tuned = json.loads((REPO_ROOT / "eval" / "unsure_real.json").read_text())
    assert settings.unsure_fg["F@claude-fable-5-2"] == tuned["single run"]["rule_all"]
    # Voted: the user's agreement rule replaced the tuned one (kept in eval/unsure_real.json as measured).
    assert unsure_rule("F", "claude-fable-5-2", votes=3) == {"kind": "agreement"}


def test_real_reasons_fire_on_enabled_signals_only():
    from app.pipeline import unsure_reasons_real
    rule = {"kind": "real", "t_material": 0.0, "t_shape": 0.55, "t_gap": 0.15, "palette": False, "agree": 0}
    assert unsure_reasons_real(rule, 0.1, 0.9, 0.5) == []                       # material confidence is off
    assert unsure_reasons_real(rule, 0.9, 0.5, 0.5)[0].startswith("low shape confidence")
    assert unsure_reasons_real(rule, 0.9, 0.9, 0.1)[0].startswith("the top two materials are close")
    assert unsure_reasons_real({**rule, "agree": 3}, 0.9, 0.9, 0.5, agreement=2, votes=3) == ["only 2 of 3 runs agree"]


def test_default_is_the_item_6_winner():
    from eval.report_real import default_rule, load, candidates
    from eval.real_sets import dev_boxes
    rule = default_rule(candidates(load(), dev_boxes()))
    assert rule["winner"] == "F|claude-fable-5-2|light=auto"
    # The user then chose 3 votes with the agreement flag (before the held-out test).
    assert (settings.app_method, settings.app_model, settings.app_effort, settings.app_votes) == \
        ("F", "claude-fable-5-2", "medium", 3)
    assert not settings.app_palette_hint and not settings.app_context and settings.app_options == 13
    assert not settings.app_shape_filter
