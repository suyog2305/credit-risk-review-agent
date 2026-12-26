"""Rating rubric (rules-engine-spec section 8).

Three pieces:
- STEP 0: which DSCR governs (trailing or stabilized, by stage).
- Decision table: top-down, stop at the first match. Blank input -> INPUT_NEEDED.
- Override check and rating action (bank grade vs reviewer grade).
"""

from __future__ import annotations

from creditlens.models import LoanFacts, RubricResult, Stage, StageInputs
from creditlens.rules.policy import grade_ordinal, override_reason_codes, rubric_param

PASS_LABEL = "1-4 Pass"
PASS_REFERENCE_ORDINAL = 8  # "1-4 Pass" spans ordinals 1-8; departures count from 8


def governing_dscr(trailing: float | None, stage: StageInputs | None) -> tuple[float | None, str]:
    """STEP 0. Returns (governing DSCR, basis description). Never turns blank into 0."""
    if stage is None or stage.stage is None:
        return None, "stage not stated"
    if stage.stage in (Stage.STABILIZED, Stage.WORKOUT):
        return trailing, "trailing"
    # lease_up / construction: stabilized basis only if on plan, carried and the pro forma clears 1.00
    stabilized_ok = (
        stage.on_plan is True
        and stage.carried is True
        and stage.stabilized_dscr is not None
        and stage.stabilized_dscr >= rubric_param("stabilized_dscr_floor")
    )
    if stabilized_ok:
        return stage.stabilized_dscr, "stabilized (STEP 0)"
    return trailing, "trailing (STEP 0 conditions not met)"


def _yes_no(field) -> bool | None:
    return None if field.value is None else bool(field.value)


def grade_decision(
    governing: float | None,
    facts: LoanFacts,
    coverage: float | None,
    liquidity: float | None,
) -> RubricResult:
    """Decision table. Rows are checked in order; the first match wins."""
    floor = rubric_param("dscr_floor")
    min_coverage = rubric_param("min_collateral_coverage")
    min_liquidity = rubric_param("min_guarantor_liquidity")
    notes: list[str] = []

    if governing is None:
        return RubricResult(status="INPUT_NEEDED", missing_inputs=["governing DSCR"], notes=notes)

    # Row 1 needs nonaccrual. The spec's input-needed list does not include nonaccrual,
    # so a blank nonaccrual does not fire row 1 and is recorded as a note.
    nonaccrual = _yes_no(facts.nonaccrual)
    if nonaccrual is None:
        notes.append("nonaccrual not stated; row 1 not applied")
    elif nonaccrual:
        recovery_path = _yes_no(facts.recovery_path)
        if recovery_path is None:
            return RubricResult(status="INPUT_NEEDED", missing_inputs=["recovery_path"], notes=notes)
        if not recovery_path:
            return RubricResult(status="GRADED", baseline_label="9-Loss", rule_number=1, notes=notes)

    if governing < floor:
        recovery_improbable = _yes_no(facts.recovery_improbable)
        if recovery_improbable is None:
            return RubricResult(status="INPUT_NEEDED", missing_inputs=["recovery_improbable"], notes=notes)
        if recovery_improbable:
            return RubricResult(status="GRADED", baseline_label="8-Doubtful", rule_number=2, notes=notes)

        # Row 3 tests NOT(coverage AND liquidity AND support). Kleene logic: one known False
        # makes the conjunction False even if support is blank, so row 3 still applies.
        support = _yes_no(facts.support_demonstrated)
        parts = [
            None if coverage is None else coverage >= min_coverage,
            None if liquidity is None else liquidity >= min_liquidity,
            support,
        ]
        if any(part is False for part in parts):
            return RubricResult(status="GRADED", baseline_label="7-Substandard", rule_number=3, notes=notes)
        if any(part is None for part in parts):
            missing = []
            if parts[0] is None:
                missing.append("collateral coverage")
            if parts[1] is None:
                missing.append("guarantor liquidity")
            if parts[2] is None:
                missing.append("support_demonstrated")
            return RubricResult(status="INPUT_NEEDED", missing_inputs=missing, notes=notes)
        return RubricResult(status="GRADED", baseline_label="6-Special Mention", rule_number=4, notes=notes)

    declining = _yes_no(facts.declining_or_stale_or_elevated)
    if declining is None:
        return RubricResult(
            status="INPUT_NEEDED", missing_inputs=["declining/stale/elevated flag"], notes=notes
        )
    if declining:
        return RubricResult(status="GRADED", baseline_label="5-Watch", rule_number=5, notes=notes)
    return RubricResult(status="GRADED", baseline_label=PASS_LABEL, rule_number=6, notes=notes)


def override_check(
    rubric: RubricResult, reviewer_ordinal: int | None, reason_code: str | None
) -> tuple[str, int | None]:
    """Reviewer grade vs baseline. Returns (OK / CAP / REASON, notches) or ("", None) if not run."""
    if reviewer_ordinal is None or rubric.status != "GRADED":
        return "", None
    if rubric.baseline_label == PASS_LABEL:
        notches = max(0, reviewer_ordinal - PASS_REFERENCE_ORDINAL)
    else:
        notches = abs(reviewer_ordinal - grade_ordinal(rubric.baseline_label))
    if notches == 0:
        return "OK", 0
    if notches > rubric_param("max_override_notches"):
        return "CAP", notches
    if reason_code is None or reason_code not in override_reason_codes():
        return "REASON", notches
    return "OK", notches


def rating_action(bank_ordinal: int | None, reviewer_ordinal: int | None) -> str | None:
    """Bank grade vs reviewer grade. Higher ordinal is worse, so a positive difference is a downgrade."""
    if bank_ordinal is None or reviewer_ordinal is None:
        return None
    diff = reviewer_ordinal - bank_ordinal
    if diff == 0:
        return "CONCUR"
    if diff > 0:
        return f"DOWNGRADE {diff}"
    return f"UPGRADE {-diff}"


