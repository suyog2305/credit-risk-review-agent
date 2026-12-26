"""Ratio calculations (rules-engine-spec section 6).

Conventions:
- A blank input gives None, and so does a zero denominator. Never 0.
- Amounts in $000; ratios are decimals. Rounding happens only for display.
- Annual debt service is contractual monthly P&I x 12.
"""

from __future__ import annotations

from creditlens.models import ExtractedField, LoanFacts, Ratios, StageInputs
from creditlens.rules.rubric import governing_dscr


def _num(field: ExtractedField) -> float | None:
    return None if field.value is None else float(field.value)


def _div(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return numerator / denominator


def noi(facts: LoanFacts) -> float | None:
    """Gross revenue - vacancy - operating expenses. Operating basis only."""
    revenue, vacancy, opex = _num(facts.gross_revenue), _num(facts.vacancy), _num(facts.opex)
    if revenue is None or vacancy is None or opex is None:
        return None
    return revenue - vacancy - opex


def annual_debt_service(facts: LoanFacts) -> float | None:
    monthly = _num(facts.monthly_pi)
    return None if monthly is None else monthly * 12


def compute_ratios(facts: LoanFacts, stage: StageInputs | None) -> Ratios:
    noi_value = noi(facts)
    ds = annual_debt_service(facts)
    commitment = _num(facts.commitment)
    appraised = _num(facts.appraised_value)
    trailing = _div(noi_value, ds)
    governing, basis = governing_dscr(trailing, stage)
    return Ratios(
        noi=noi_value,
        annual_debt_service=ds,
        trailing_dscr=trailing,
        governing_dscr=governing,
        governing_basis=basis,
        ltv=_div(commitment, appraised),
        supervisory_ltv=_div(_num(facts.total_liens), appraised),
        collateral_coverage=_div(_num(facts.nrv), commitment),
        guarantor_liquidity_ratio=_div(_num(facts.guarantor_liquidity), commitment),
        debt_yield=_div(noi_value, commitment),
    )
