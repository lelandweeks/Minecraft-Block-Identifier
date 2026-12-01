import json
import math

from app.config import REPO_ROOT, settings
from app.pipeline import unsure_reasons
from eval.unsure_fg import FIX1, FIX2, SETS, flag, flag_h, rows


def test_config_matches_tuned_rule():
    tuned = json.loads((REPO_ROOT / "eval" / "unsure_fg.json").read_text())
    for c, u in tuned.items():
        assert settings.unsure_fg[c] == u["chosen"], c


def test_app_rule_flags_the_same_tiles_as_the_tuning_script():
    store = json.loads((REPO_ROOT / "eval" / "results_fg.json").read_text())["by_condition"]
    for c in ("F", "G", "H", "H2"):
        st, r = store[c], settings.unsure_fg[c]
        if c in ("F", "G"):
            p, fn = (r["t_material"], r["t_shape"], r["disagree"], math.inf if r["t_dist"] is None else r["t_dist"]), flag
        else:
            p, fn = (r["t_shape"], r["t_gap"]), flag_h
        for fx in SETS:
            want = [fn(x, *p) for x in rows(c, st, fx)]
            got = [st[k]["unsure"] for k in st if k.startswith(fx + "|") and "error" not in st[k]]
            assert sorted(want) == sorted(got), (c, fx)


def test_reasons_name_each_signal():
    rule = {"t_material": 0.5, "t_shape": 0.5, "disagree": True, "t_dist": 0.3}
    assert unsure_reasons("F", 0.9, 0.9, "stone", 0.1, "stone", rule=rule) == []
    out = unsure_reasons("F", 0.2, 0.3, "andesite", 0.4, "stone", "no fence exists for stone", rule=rule)
    assert out[0] == "no fence exists for stone" and len(out) == 5
