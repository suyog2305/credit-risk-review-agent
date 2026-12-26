"""Golden tests: the rules engine on the four cases in docs/test-cases.md (no LLM).

Expected values are copied from the test-case table. Ratios are compared to two decimals,
matching how the table states them.
"""

import pytest

from creditlens.rules import compute
from tests.golden_fixtures import CASE_01, CASE_02, CASE_03, CASE_03B, CASE_04


def run(case):
    return compute(case["facts"], case["selectors"], case["stage"], case["reviewer_grade"])


def test_case_01_clean_pass_is_green():
    r = run(CASE_01)
    assert r.ratios.trailing_dscr == pytest.approx(1.41, abs=0.005)
    assert r.ratios.ltv == pytest.approx(0.643, abs=0.001)
    assert r.ratios.debt_yield == pytest.approx(0.144, abs=0.001)
    assert r.exception_count == 0
    assert r.rubric.baseline_label == "1-4 Pass" and r.rubric.rule_number == 6
    assert r.rating_action == "CONCUR"
    assert r.override_check == "OK"
    assert r.tier == "GREEN"
    assert r.open_gates == 0
    results = {t.test: t.result for t in r.tests}
    assert results["LTV vs property max"] == "PASS"
    assert results["Supervisory LTV"] == "PASS"
    assert results["Governing DSCR vs min"] == "PASS"
    assert results["Term vs max"] == "PASS"
    assert results["Amortization vs max"] == "PASS"
    assert results["Post-distribution DSCR"] == "N/A"
    assert results["Debt yield"] == "MONITOR"


def test_case_02_criticized_non_recourse_is_red():
    r = run(CASE_02)
    assert r.ratios.trailing_dscr == pytest.approx(0.92, abs=0.005)
    assert r.ratios.ltv == pytest.approx(0.667, abs=0.001)
    assert r.ratios.collateral_coverage == pytest.approx(1.44, abs=0.005)
    assert r.ratios.guarantor_liquidity_ratio == pytest.approx(0.60, abs=0.005)
    assert r.exception_count == 3
    exceptions = sorted((f.exception_id, f.severity) for f in r.findings)
    assert exceptions == [("EX-1", "M"), ("EX-3", "H"), ("EX-5", "M")]
    assert r.rubric.rule_number == 4 and r.rubric.baseline_label == "6-Special Mention"
    assert r.rating_action == "DOWNGRADE 3"
    assert r.override_check == "OK"
    assert r.tier == "RED"
    assert r.open_gates == 0


def test_case_03_lease_up_uses_stabilized_dscr_and_upgrades():
    r = run(CASE_03)
    assert r.ratios.trailing_dscr == pytest.approx(0.70, abs=0.005)
    assert r.ratios.governing_dscr == pytest.approx(1.25)
    assert r.ratios.governing_basis.startswith("stabilized")
    assert r.ratios.ltv == pytest.approx(0.741, abs=0.001)
    assert r.exception_count == 0
    assert r.rubric.baseline_label == "1-4 Pass"
    assert r.rating_action == "UPGRADE 2"
    assert r.tier == "GREEN"
    assert r.open_gates == 0


def test_case_03b_no_carry_falls_back_to_trailing_and_is_red():
    r = run(CASE_03B)
    assert r.ratios.governing_dscr == pytest.approx(0.70, abs=0.005)
    assert r.ratios.governing_basis.startswith("trailing")
    assert r.ratios.collateral_coverage == pytest.approx(1.025, abs=0.001)
    assert {f.exception_id for f in r.findings} == {"EX-3"}
    assert r.rubric.rule_number == 3 and r.rubric.baseline_label == "7-Substandard"
    assert r.tier == "RED"


def test_case_04_missing_operating_statement_is_input_needed_not_graded():
    r = run(CASE_04)
    assert r.ratios.noi is None
    assert r.ratios.trailing_dscr is None
    assert r.rubric.status == "INPUT_NEEDED"
    assert r.rubric.baseline_label is None
    results = {t.test: t for t in r.tests}
    assert results["Governing DSCR vs min"].result == ""  # blank is not an EXCEPTION
    assert r.exception_count == 0
    gates = {g.id: g.status for g in r.gates}
    assert gates["G-DSCR"] == "BLOCK"
    assert r.tier is None  # no reviewer grade yet
