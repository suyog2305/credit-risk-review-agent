"""Section 5 policy tests (rules-engine-spec section 7).

Blank actual -> result "" (not run). A blank governing DSCR never produces an EXCEPTION;
it raises gate G-DSCR instead. Findings come only from the EX-n list in the policy file.
"""

from __future__ import annotations

from creditlens.models import Finding, Ratios, Recourse, Selectors, SectionTest
from creditlens.rules.policy import (
    load_policy,
    property_limits,
    section5_param,
    supervisory_ltv_limit,
)


def _severity(exception_id: str, reviewer_ordinal: int | None) -> str | None:
    """Default severity from policy, or the EX-3 rule (depends on the reviewer grade)."""
    row = load_policy()["reportable_exceptions"][exception_id]
    if "default_severity" in row:
        return row["default_severity"]
    # EX-3: H if reviewer grade ordinal >= 6, else M. Unknown reviewer grade -> not assigned.
    if reviewer_ordinal is None:
        return None
    return "H" if reviewer_ordinal >= 6 else "M"


def _label(exception_id: str) -> str:
    return load_policy()["reportable_exceptions"][exception_id]["label"]


def _max_test(
    name: str, actual: float | None, limit: float, exception_id: str, reviewer_ordinal: int | None,
    tolerance: float = 0.0,
) -> SectionTest:
    if actual is None:
        return SectionTest(test=name, actual=None, limit=limit, result="")
    if actual <= limit + tolerance:
        return SectionTest(test=name, actual=actual, limit=limit, result="PASS")
    return SectionTest(
        test=name, actual=actual, limit=limit, result="EXCEPTION", exception_id=exception_id,
        severity=_severity(exception_id, reviewer_ordinal),
    )


def run_section5(
    ratios: Ratios,
    selectors: Selectors,
    term_yrs: float | None,
    amort_yrs: float | None,
    reviewer_ordinal: int | None,
) -> tuple[list[SectionTest], list[Finding]]:
    """Run every Section 5 test and collect the reportable findings."""
    if selectors.property_type is None or selectors.recourse is None or selectors.collateral_type is None:
        # Cannot test without selectors; gate G-SEL blocks the run.
        return [], []

    limits = property_limits(selectors.property_type, selectors.recourse)
    tests: list[SectionTest] = []

    tests.append(_max_test("LTV vs property max", ratios.ltv, limits.max_ltv, "EX-1", reviewer_ordinal))
    tests.append(_max_test(
        "Supervisory LTV", ratios.supervisory_ltv, supervisory_ltv_limit(selectors.collateral_type),
        "EX-2", reviewer_ordinal,
    ))

    # Governing DSCR vs minimum. Benchmark-only property rows report MONITOR, not EXCEPTION.
    dscr = ratios.governing_dscr
    if dscr is None:
        tests.append(SectionTest(test="Governing DSCR vs min", limit=limits.min_dscr, result="",
                                 note="governing DSCR blank; gate G-DSCR"))
    elif dscr >= limits.min_dscr:
        tests.append(SectionTest(test="Governing DSCR vs min", actual=dscr, limit=limits.min_dscr, result="PASS"))
    elif limits.benchmark_only:
        tests.append(SectionTest(test="Governing DSCR vs min", actual=dscr, limit=limits.min_dscr,
                                 result="MONITOR", note="benchmark-only property type"))
    else:
        tests.append(SectionTest(
            test="Governing DSCR vs min", actual=dscr, limit=limits.min_dscr, result="EXCEPTION",
            exception_id="EX-3", severity=_severity("EX-3", reviewer_ordinal),
        ))

    tests.append(_max_test(
        "Term vs max", term_yrs, limits.max_term_yrs, "EX-4", reviewer_ordinal,
        tolerance=section5_param("term_tolerance_yrs"),
    ))
    tests.append(_max_test("Amortization vs max", amort_yrs, limits.max_amort_yrs, "EX-5", reviewer_ordinal))

    # Post-distribution DSCR: non-recourse only, guideline only, never an exception.
    # The spec gives no input for it, so it is not run here and is flagged.
    if selectors.recourse is Recourse.RECOURSE:
        tests.append(SectionTest(test="Post-distribution DSCR", result="N/A", note="recourse"))
    else:
        tests.append(SectionTest(
            test="Post-distribution DSCR", limit=section5_param("post_distribution_dscr_min"), result="",
            note="no post-distribution input in fact set; not run",
        ))

    # Debt yield: always MONITOR (blank -> not run).
    if ratios.debt_yield is None:
        tests.append(SectionTest(test="Debt yield", result=""))
    else:
        tests.append(SectionTest(test="Debt yield", actual=ratios.debt_yield, result="MONITOR"))

    findings = [
        Finding(
            exception_id=t.exception_id,
            label=_label(t.exception_id),
            severity=t.severity,
            detail=f"{t.test}: actual {t.actual} vs limit {t.limit}",
        )
        for t in tests
        if t.result == "EXCEPTION"
    ]
    return tests, findings
