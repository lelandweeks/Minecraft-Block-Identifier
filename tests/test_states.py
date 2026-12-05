from app.states import state_of


def test_likely_needs_score_and_agreement():
    assert state_of(0.75, 3, 3, False) == "likely"
    assert state_of(0.7499, 3, 3, False) == "check"
    assert state_of(None, 3, 3, False) == "check"


def test_unsure_on_disagreement_or_dark():
    assert state_of(0.9, 2, 3, False) == "unsure"
    assert state_of(0.9, 3, 3, True) == "unsure"


def test_one_run_is_never_likely():
    assert state_of(0.95, 1, 1, False) == "check"
