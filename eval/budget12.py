"""PR #12's budget: $15 of new spend in all, counted on both ledgers together (the eval ledger
cache/spend_key2.json and the app ledger cache/app_spend.json), from their totals when PR #12 started. Every PR #12
runner checks the projection against room() before spending."""
from __future__ import annotations

import json

from app.config import settings

START_EVAL_USD = 54.8479   # cache/spend_key2.json at the start of PR #12
START_APP_USD = 3.0936     # cache/app_spend.json at the start of PR #12
BUDGET_USD = 15.0


def _total(path) -> float:
    return json.loads(path.read_text())["total_usd"] if path.is_file() else 0.0


def spent() -> float:
    return round(_total(settings.spend_ledger) - START_EVAL_USD + _total(settings.app_ledger) - START_APP_USD, 4)


def room() -> float:
    return round(BUDGET_USD - spent(), 4)


def line() -> str:
    return f"PR #12 new spend: ${spent():.4f} of ${BUDGET_USD:.2f} (room ${room():.4f})."
