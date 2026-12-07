import json

from app.config import REPO_ROOT, settings
from app.pipeline import METHOD, unsure_rule


def test_real_rules_match_eval_unsure_real():
    tuned = json.loads((REPO_ROOT / "eval" / "results" / "unsure_real.json").read_text())
    assert settings.unsure_fg["F@claude-fable-5-2"] == tuned["single run"]["rule_all"]
    # Voted: the user's agreement rule replaced the tuned one (kept in eval/results/unsure_real.json as measured).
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
    assert (METHOD, settings.app_model, settings.app_effort, settings.app_votes) == ("F", "claude-fable-5-2", "medium", 3)
    assert not settings.app_context and settings.app_options == 13
    assert not settings.app_shape_filter
