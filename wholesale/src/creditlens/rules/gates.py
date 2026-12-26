"""Integrity gates (rules-engine-spec section 10). Each gate returns OK, BLOCK or FIX.

Narrative gates (G-NAR, G-ACT) need the drafted narrative, so they run after the
narrate node, in agents/critic.py. This module covers the gates that need only the facts.
"""

from __future__ import annotations

from creditlens.models import GateResult, LoanFacts, Selectors, Stage, StageInputs
from creditlens.rules.policy import grade_ordinal


def _gate(gid: str, name: str, status: str, message: str = "") -> GateResult:
    return GateResult(id=gid, name=name, status=status, message=message or ("OK" if status == "OK" else ""))


def run_gates(
    facts: LoanFacts,
    selectors: Selectors | None,
    stage: StageInputs | None,
    governing_dscr: float | None,
    reviewer_grade: str | None,
    override_status: str,
    citation_failures: list[str],
) -> list[GateResult]:
    gates: list[GateResult] = []

    # G-SEL: all three selectors set
    blanks = []
    if selectors is None or selectors.property_type is None:
        blanks.append("property_type")
    if selectors is None or selectors.recourse is None:
        blanks.append("recourse")
    if selectors is None or selectors.collateral_type is None:
        blanks.append("collateral_type")
    gates.append(_gate("G-SEL", "Selectors set", "BLOCK" if blanks else "OK",
                       f"blank: {', '.join(blanks)}" if blanks else ""))

    # G-EXP: outstanding must not exceed commitment
    commitment, outstanding = facts.commitment.value, facts.outstanding.value
    exp_fix = commitment is not None and outstanding is not None and outstanding > commitment
    gates.append(_gate("G-EXP", "Exposure integrity", "FIX" if exp_fix else "OK",
                       "outstanding exceeds commitment" if exp_fix else ""))

    # G-DS: any period with revenue must carry debt service
    ds_block = facts.gross_revenue.value is not None and facts.monthly_pi.value is None
    gates.append(_gate("G-DS", "Debt service populated", "BLOCK" if ds_block else "OK",
                       "revenue stated but no debt service" if ds_block else ""))

    # G-DSCR: a blank governing DSCR is never treated as zero
    gates.append(_gate("G-DSCR", "Governing DSCR present", "BLOCK" if governing_dscr is None else "OK",
                       "governing DSCR blank" if governing_dscr is None else ""))

    # G-CIT: every populated field has a verified citation. A field the verifier rejected is nulled,
    # so it must be reported from citation_failures; it cannot be found by its value.
    cit_fail = set(citation_failures)
    for name in type(facts).model_fields:
        field = getattr(facts, name)
        if field.value is not None and field.citation is None:
            cit_fail.add(name)
    cit_fail = sorted(cit_fail)
    gates.append(_gate("G-CIT", "Citations", "FIX" if cit_fail else "OK",
                       f"unverified: {', '.join(cit_fail)}" if cit_fail else ""))

    # G-SUP: supervisory basis needs total liens >= commitment
    liens = facts.total_liens.value
    sup_fix = commitment is not None and liens is not None and liens < commitment
    gates.append(_gate("G-SUP", "Supervisory basis", "FIX" if sup_fix else "OK",
                       "total liens below commitment" if sup_fix else ""))

    # G-RATE: reviewer grade must be on the scale
    if reviewer_grade is None:
        gates.append(_gate("G-RATE", "Rating string", "BLOCK", "reviewer grade not selected"))
    elif grade_ordinal(reviewer_grade) is None:
        gates.append(_gate("G-RATE", "Rating string", "FIX", f"'{reviewer_grade}' not on the grade scale"))
    else:
        gates.append(_gate("G-RATE", "Rating string", "OK"))

    # G-OVR: override control must pass
    gates.append(_gate("G-OVR", "Override control", "FIX" if override_status in ("CAP", "REASON") else "OK",
                       f"override check: {override_status}" if override_status in ("CAP", "REASON") else ""))

    # G-STAGE: lease-up or construction needs the stage evidence
    stage_missing = []
    if stage is not None and stage.stage in (Stage.LEASE_UP, Stage.CONSTRUCTION):
        if stage.on_plan is None:
            stage_missing.append("on_plan")
        if stage.carried is None:
            stage_missing.append("carried")
        if stage.stabilized_dscr is None:
            stage_missing.append("stabilized_dscr")
    gates.append(_gate("G-STAGE", "Stage evidence", "BLOCK" if stage_missing else "OK",
                       f"missing: {', '.join(stage_missing)}" if stage_missing else ""))

    return gates
