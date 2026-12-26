"""Section 5 tests: blank handling, benchmark-only MONITOR, term tolerance, EX-3 severity rule."""

from creditlens.models import CollateralType, PropertyType, Ratios, Recourse, Selectors
from creditlens.rules.section5 import run_section5


def _sel(property_type, recourse=Recourse.RECOURSE):
    return Selectors(property_type=PropertyType(property_type), recourse=recourse,
                     collateral_type=CollateralType.IMPROVED_PROPERTY)


SEL = _sel("multifamily")


def _ratios(**kw):
    base = dict(ltv=0.5, supervisory_ltv=0.5, governing_dscr=2.0, debt_yield=0.1)
    base.update(kw)
    return Ratios(**base)


def _by_name(tests):
    return {t.test: t for t in tests}


def test_term_tolerance_allows_eight_hundredths_of_a_year():
    tests, _ = run_section5(_ratios(), SEL, term_yrs=10.08, amort_yrs=20, reviewer_ordinal=7)
    assert _by_name(tests)["Term vs max"].result == "PASS"
    tests, findings = run_section5(_ratios(), SEL, term_yrs=10.09, amort_yrs=20, reviewer_ordinal=7)
    assert _by_name(tests)["Term vs max"].result == "EXCEPTION"
    assert [f.exception_id for f in findings] == ["EX-4"]


def test_blank_actual_is_not_run_not_exception():
    tests, findings = run_section5(_ratios(ltv=None, governing_dscr=None), SEL,
                                   term_yrs=None, amort_yrs=None, reviewer_ordinal=7)
    b = _by_name(tests)
    assert b["LTV vs property max"].result == ""
    assert b["Governing DSCR vs min"].result == ""
    assert b["Term vs max"].result == ""
    assert findings == []


def test_benchmark_only_property_breach_is_monitor_not_exception():
    sel = _sel("special_purpose")
    tests, findings = run_section5(_ratios(governing_dscr=1.0), sel, 5, 20, 7)
    assert _by_name(tests)["Governing DSCR vs min"].result == "MONITOR"
    assert not any(f.exception_id == "EX-3" for f in findings)


def test_ex3_severity_is_high_at_grade_six_or_worse_else_medium():
    sel = _sel("office")
    _, f_high = run_section5(_ratios(governing_dscr=0.9), sel, 5, 20, reviewer_ordinal=10)
    _, f_med = run_section5(_ratios(governing_dscr=0.9), sel, 5, 20, reviewer_ordinal=5)
    assert [f.severity for f in f_high if f.exception_id == "EX-3"] == ["H"]
    assert [f.severity for f in f_med if f.exception_id == "EX-3"] == ["M"]


def test_ex3_severity_unassigned_without_reviewer_grade():
    sel = _sel("office")
    _, findings = run_section5(_ratios(governing_dscr=0.9), sel, 5, 20, reviewer_ordinal=None)
    assert [f.severity for f in findings if f.exception_id == "EX-3"] == [None]


def test_post_distribution_is_na_on_recourse_and_never_an_exception():
    tests, _ = run_section5(_ratios(), SEL, 5, 20, 7)
    assert _by_name(tests)["Post-distribution DSCR"].result == "N/A"


def test_debt_yield_is_always_monitor_when_present():
    tests, _ = run_section5(_ratios(debt_yield=0.144), SEL, 5, 20, 7)
    assert _by_name(tests)["Debt yield"].result == "MONITOR"


def test_missing_selectors_runs_nothing():
    tests, findings = run_section5(_ratios(), Selectors(), 5, 20, 7)
    assert tests == [] and findings == []
