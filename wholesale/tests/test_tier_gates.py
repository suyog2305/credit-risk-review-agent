"""Tier thresholds and integrity gates."""

from creditlens.models import Finding, PropertyType, Selectors, Stage, StageInputs, CollateralType, Recourse
from creditlens.rules.gates import run_gates
from creditlens.rules.tier import verification_tier
from tests.golden_fixtures import facts


def _f(sev):
    return Finding(exception_id="EX-1", label="x", severity=sev, detail="x")


# ----- tier -----

def test_tier_red_at_special_mention_or_worse():
    assert verification_tier(10, 0, []) == "RED"


def test_tier_red_on_two_exceptions_or_two_highs():
    assert verification_tier(7, 2, []) == "RED"
    assert verification_tier(7, 0, [_f("H"), _f("H")]) == "RED"


def test_tier_amber_on_watch_one_exception_one_high_or_two_mediums():
    assert verification_tier(9, 0, []) == "AMBER"
    assert verification_tier(7, 1, []) == "AMBER"
    assert verification_tier(7, 0, [_f("H")]) == "AMBER"
    assert verification_tier(7, 0, [_f("M"), _f("M")]) == "AMBER"


def test_tier_green_otherwise_and_none_without_reviewer():
    assert verification_tier(7, 0, [_f("M")]) == "GREEN"
    assert verification_tier(None, 0, []) is None


# ----- gates -----

SEL_OK = Selectors(property_type=PropertyType.OFFICE, recourse=Recourse.RECOURSE,
                   collateral_type=CollateralType.IMPROVED_PROPERTY)


def _gates(f=None, sel=SEL_OK, stage=None, dscr=1.5, grade="4-Acceptable", ovr="OK", cit=()):
    f = f or facts(commitment=100, outstanding=90, total_liens=100, gross_revenue=10, vacancy=0,
                   opex=1, monthly_pi=1)
    return {g.id: g.status for g in run_gates(f, sel, stage or StageInputs(stage=Stage.STABILIZED),
                                              dscr, grade, ovr, list(cit))}


def test_clean_facts_all_ok():
    assert set(_gates().values()) == {"OK"}


def test_selectors_blank_blocks():
    assert _gates(sel=Selectors())["G-SEL"] == "BLOCK"


def test_outstanding_above_commitment_is_fix():
    f = facts(commitment=100, outstanding=120, total_liens=120)
    assert _gates(f)["G-EXP"] == "FIX"


def test_revenue_without_debt_service_blocks():
    f = facts(commitment=100, gross_revenue=10, vacancy=0, opex=1)
    assert _gates(f)["G-DS"] == "BLOCK"


def test_blank_governing_dscr_blocks_g_dscr():
    assert _gates(dscr=None)["G-DSCR"] == "BLOCK"


def test_liens_below_commitment_is_fix():
    f = facts(commitment=100, total_liens=90)
    assert _gates(f)["G-SUP"] == "FIX"


def test_failed_citation_is_fix():
    assert _gates(cit=["commitment"])["G-CIT"] == "FIX"


def test_reviewer_grade_off_scale_is_fix_and_blank_blocks():
    assert _gates(grade="4-Acceptable-ish")["G-RATE"] == "FIX"
    assert _gates(grade=None)["G-RATE"] == "BLOCK"


def test_override_failure_is_fix():
    assert _gates(ovr="REASON")["G-OVR"] == "FIX"


def test_lease_up_without_stage_evidence_blocks():
    stage = StageInputs(stage=Stage.LEASE_UP, on_plan=True, carried=None, stabilized_dscr=None)
    assert _gates(stage=stage)["G-STAGE"] == "BLOCK"
