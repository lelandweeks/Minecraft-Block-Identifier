"""The three states a marker shows (the page computes the same rule in JavaScript from /api/config's likely_score).

- "likely": the top block's score (material score x shape score, means over the runs; app/main.top3_blocks) is
  LIKELY_SCORE or higher and every run agrees on material and shape (needs more than one run).
- "unsure": the runs disagree, or the box is too dark (block_luma under light.DARK_LUMA).
- "check": everything else.

LIKELY_SCORE = 0.75 is the top band of the model's own score in docs/EVALUATION.md. The bands were fixed in pull request #9 before its runs
were looked at; this rule was built afterwards, on the same boxes (so the state table is not a fresh test).
"""
from __future__ import annotations

LIKELY_SCORE = 0.75
STATES = ("likely", "check", "unsure")
LABEL = {"likely": "Likely right", "check": "Check this", "unsure": "Unsure"}


def state_of(score: float | None, agreement: int, votes: int, too_dark: bool) -> str:
    if (votes > 1 and agreement < votes) or too_dark:
        return "unsure"
    if votes > 1 and agreement == votes and (score or 0.0) >= LIKELY_SCORE:
        return "likely"
    return "check"
