"""Ratio edge cases: blank and zero are never 0."""

import pytest

from creditlens.models import Stage, StageInputs
from creditlens.rules.ratios import compute_ratios
from tests.golden_fixtures import facts


def test_blank_operating_statement_gives_none_not_zero():
    r = compute_ratios(facts(commitment=12000, appraised_value=16000, monthly_pi=75),
                       StageInputs(stage=Stage.STABILIZED))
    assert r.noi is None and r.trailing_dscr is None and r.debt_yield is None
    assert r.ltv == pytest.approx(0.75)  # LTV does not need the operating statement


def test_zero_vacancy_is_a_stated_value_not_a_blank():
    r = compute_ratios(facts(gross_revenue=1000, vacancy=0, opex=400, monthly_pi=10),
                       StageInputs(stage=Stage.STABILIZED))
    assert r.noi == pytest.approx(600)


def test_missing_vacancy_blanks_noi():
    r = compute_ratios(facts(gross_revenue=1000, opex=400, monthly_pi=10),
                       StageInputs(stage=Stage.STABILIZED))
    assert r.noi is None


def test_zero_denominator_gives_none():
    r = compute_ratios(facts(commitment=0, appraised_value=100, gross_revenue=10, vacancy=0,
                             opex=0, monthly_pi=0), StageInputs(stage=Stage.STABILIZED))
    assert r.trailing_dscr is None   # debt service is zero, so DSCR is undefined
    assert r.ltv == pytest.approx(0.0)  # 0 / 100 is a real, stated 0
    assert r.debt_yield is None      # commitment is zero, so debt yield is undefined


def test_annual_debt_service_is_monthly_times_twelve():
    r = compute_ratios(facts(monthly_pi=154.1667), None)
    assert r.annual_debt_service == pytest.approx(1850.0004)


def test_no_stage_means_governing_dscr_blank():
    r = compute_ratios(facts(gross_revenue=2600, vacancy=0, opex=0, monthly_pi=100), None)
    assert r.trailing_dscr is not None
    assert r.governing_dscr is None
