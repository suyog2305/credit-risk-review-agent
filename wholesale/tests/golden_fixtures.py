"""Ground-truth facts for the four golden cases in docs/test-cases.md.

These feed the rules engine directly (no LLM). Each populated value gets a synthetic
citation so it passes the model's citation rule. Blank values are "Not stated".
Amounts are $000.
"""

from __future__ import annotations

from creditlens.models import (
    Citation,
    CollateralType,
    ExtractedField,
    LoanFacts,
    PropertyType,
    Recourse,
    Selectors,
    Stage,
    StageInputs,
)


def F(value) -> ExtractedField:
    if value is None:
        return ExtractedField(reason_if_missing="Not stated")
    return ExtractedField(
        value=value, citation=Citation(doc="ground_truth", page=1, quote=str(value))
    )


def facts(**overrides) -> LoanFacts:
    base = dict(
        commitment=None, outstanding=None, total_liens=None, appraised_value=None, nrv=None,
        gross_revenue=None, vacancy=None, opex=None, monthly_pi=None, term_yrs=None,
        amort_yrs=None, guarantor_liquidity=None, bank_grade=None, nonaccrual=None,
        declining_or_stale_or_elevated=None, recovery_path=None, recovery_improbable=None,
        support_demonstrated=None,
    )
    base.update(overrides)
    return LoanFacts(**{k: F(v) for k, v in base.items()})


# case_01: Lakeview Suites LLC (hotel, clean pass) -> GREEN
CASE_01 = dict(
    facts=facts(
        commitment=18000, outstanding=17400, total_liens=18000, appraised_value=28000, nrv=21000,
        gross_revenue=9800, vacancy=0, opex=7200, monthly_pi=154.1667, term_yrs=10, amort_yrs=25,
        guarantor_liquidity=9000, bank_grade="4-Acceptable", nonaccrual=False,
        declining_or_stale_or_elevated=False,
    ),
    selectors=Selectors(property_type=PropertyType.HOTEL, recourse=Recourse.RECOURSE,
                        collateral_type=CollateralType.IMPROVED_PROPERTY),
    stage=StageInputs(stage=Stage.STABILIZED),
    reviewer_grade="4-Acceptable",
)

# case_02: Harbor Point Retail LP (anchored retail, criticized) -> RED
CASE_02 = dict(
    facts=facts(
        commitment=30000, outstanding=30000, total_liens=30000, appraised_value=45000, nrv=43200,
        gross_revenue=4100, vacancy=300, opex=1500, monthly_pi=208.3333, term_yrs=7, amort_yrs=30,
        guarantor_liquidity=18000, bank_grade="4-Acceptable", recovery_improbable=False,
        support_demonstrated=True,
    ),
    selectors=Selectors(property_type=PropertyType.RETAIL_ANCHORED, recourse=Recourse.NON_RECOURSE,
                        collateral_type=CollateralType.IMPROVED_PROPERTY),
    stage=StageInputs(stage=Stage.STABILIZED),
    reviewer_grade="6-Special Mention",
)

# case_03: Maple Ridge Apartments LLC (multifamily lease-up) -> GREEN, tests STEP 0
CASE_03 = dict(
    facts=facts(
        commitment=20000, outstanding=19000, total_liens=20000, appraised_value=27000, nrv=20500,
        gross_revenue=2300, vacancy=520, opex=800, monthly_pi=116.6667, term_yrs=5, amort_yrs=30,
        guarantor_liquidity=6000, bank_grade="6-Special Mention", nonaccrual=False,
        declining_or_stale_or_elevated=False,
    ),
    selectors=Selectors(property_type=PropertyType.MULTIFAMILY, recourse=Recourse.RECOURSE,
                        collateral_type=CollateralType.IMPROVED_PROPERTY),
    stage=StageInputs(stage=Stage.LEASE_UP, on_plan=True, carried=True, stabilized_dscr=1.25),
    reviewer_grade="4W-Acceptable/Weak",
)

# case_03b: negative variant. Same as 03 with 6 months reserve (carried = No).
# NOTE: the test-cases table does not state recovery_improbable for this variant. The spec
# needs it whenever DSCR < 1.00, so it is set to "No" here. Confirm with the owner.
CASE_03B = dict(
    facts=facts(
        commitment=20000, outstanding=19000, total_liens=20000, appraised_value=27000, nrv=20500,
        gross_revenue=2300, vacancy=520, opex=800, monthly_pi=116.6667, term_yrs=5, amort_yrs=30,
        guarantor_liquidity=6000, bank_grade="6-Special Mention", nonaccrual=False,
        declining_or_stale_or_elevated=False, recovery_improbable=False,
    ),
    selectors=Selectors(property_type=PropertyType.MULTIFAMILY, recourse=Recourse.RECOURSE,
                        collateral_type=CollateralType.IMPROVED_PROPERTY),
    stage=StageInputs(stage=Stage.LEASE_UP, on_plan=True, carried=False, stabilized_dscr=1.25),
    reviewer_grade="7-Substandard",
)

# case_04: Cedar Court Offices LLC (operating statement missing) -> INPUT_NEEDED
CASE_04 = dict(
    facts=facts(
        commitment=12000, appraised_value=16000, monthly_pi=75, bank_grade="4-Acceptable",
    ),
    selectors=Selectors(property_type=PropertyType.OFFICE, recourse=Recourse.RECOURSE,
                        collateral_type=CollateralType.IMPROVED_PROPERTY),
    stage=StageInputs(stage=Stage.STABILIZED),
    reviewer_grade=None,
)
