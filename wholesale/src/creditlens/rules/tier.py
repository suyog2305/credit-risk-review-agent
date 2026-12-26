"""Verification tier: sets how deeply a human re-performs the review (rules-engine-spec section 9).

RED   if reviewer ordinal >= 10, or exceptions >= 2, or high findings >= 2
AMBER if reviewer grade is 5-Watch, or 1 high, or 2+ medium, or exactly 1 exception
GREEN otherwise
"""

from __future__ import annotations

from creditlens.models import Finding
from creditlens.rules.policy import tier_thresholds


def verification_tier(
    reviewer_ordinal: int | None, exception_count: int, findings: list[Finding]
) -> str | None:
    if reviewer_ordinal is None:
        return None  # no reviewer grade yet, so no tier
    t = tier_thresholds()
    red, amber = t["red"], t["amber"]
    highs = sum(1 for f in findings if f.severity == "H")
    mediums = sum(1 for f in findings if f.severity == "M")

    if (
        reviewer_ordinal >= red["min_reviewer_ordinal"]
        or exception_count >= red["min_exception_count"]
        or highs >= red["min_high_findings"]
    ):
        return "RED"
    if (
        reviewer_ordinal == amber["watch_grade_ordinal"]
        or highs >= amber["min_high_findings"]
        or mediums >= amber["min_medium_findings"]
        or exception_count == amber["min_exception_count"]
    ):
        return "AMBER"
    return "GREEN"
