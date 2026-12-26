"""Deterministic compute step (architecture node 6): ratios -> Section 5 -> rubric -> override
-> rating action -> tier -> gates. Same inputs give the same output on any model.
"""

from __future__ import annotations

from creditlens.models import LoanFacts, RulesResults, Selectors, StageInputs
from creditlens.rules.gates import run_gates
from creditlens.rules.policy import grade_ordinal
from creditlens.rules.ratios import compute_ratios
from creditlens.rules.rubric import grade_decision, override_check, rating_action
from creditlens.rules.section5 import run_section5
from creditlens.rules.tier import verification_tier


def compute(
    facts: LoanFacts,
    selectors: Selectors | None,
    stage: StageInputs | None,
    reviewer_grade: str | None,
    reason_code: str | None = None,
    citation_failures: list[str] | None = None,
) -> RulesResults:
    ratios = compute_ratios(facts, stage)
    reviewer_ord = grade_ordinal(reviewer_grade)
    bank_ord = grade_ordinal(facts.bank_grade.value)

    term = None if facts.term_yrs.value is None else float(facts.term_yrs.value)
    amort = None if facts.amort_yrs.value is None else float(facts.amort_yrs.value)
    tests, findings = (
        run_section5(ratios, selectors, term, amort, reviewer_ord)
        if selectors is not None
        else ([], [])
    )
    exception_count = sum(1 for t in tests if t.result == "EXCEPTION")

    rubric = grade_decision(
        ratios.governing_dscr,
        facts,
        ratios.collateral_coverage,
        ratios.guarantor_liquidity_ratio,
    )
    override_status, notches = override_check(rubric, reviewer_ord, reason_code)
    gates = run_gates(
        facts, selectors, stage, ratios.governing_dscr, reviewer_grade,
        override_status, citation_failures or [],
    )

    return RulesResults(
        ratios=ratios,
        tests=tests,
        exception_count=exception_count,
        findings=findings,
        rubric=rubric,
        reviewer_grade=reviewer_grade,
        reviewer_ordinal=reviewer_ord,
        override_check=override_status,
        override_notches=notches,
        rating_action=rating_action(bank_ord, reviewer_ord),
        tier=verification_tier(reviewer_ord, exception_count, findings),
        gates=gates,
        open_gates=sum(1 for g in gates if g.status != "OK"),
    )
