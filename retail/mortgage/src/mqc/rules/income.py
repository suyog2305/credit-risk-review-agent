"""Income maths in plain code: the same figures always give the same answer.

Dummy bank policy (open question in the plan):
  supported monthly income = lower of (paystub run-rate, average of the W-2s / 12)
  run-rate = current-period base pay x pay periods per year / 12
  variance = (stated - supported) / supported
  above the tolerance -> fail; otherwise pass. Missing or unreadable inputs -> needs_review.
"""
from __future__ import annotations

PERIODS_PER_YEAR = {"weekly": 52, "biweekly": 26, "semi-monthly": 24, "semimonthly": 24, "monthly": 12}


def parse_money(text: str | float | int | None) -> float | None:
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    cleaned = str(text).replace("$", "").replace(",", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def evaluate(stated_monthly, pay_frequency, current_base_pay, w2_wages: list, tolerance_pct: float) -> dict:
    stated = parse_money(stated_monthly)
    base = parse_money(current_base_pay)
    freq = (pay_frequency or "").strip().lower()
    w2 = [w for w in (parse_money(x) for x in w2_wages) if w]
    problems = []
    if stated is None:
        problems.append("stated income not found on the application")
    if base is None:
        problems.append("current base pay not found on the paystub")
    if freq not in PERIODS_PER_YEAR:
        problems.append(f"pay frequency not recognised: '{pay_frequency}'")
    if len(w2) < 2:
        problems.append(f"need two years of W-2 wages, found {len(w2)}")
    if problems:
        return {"result": "needs_review", "reasons": problems}

    run_rate = base * PERIODS_PER_YEAR[freq] / 12
    w2_avg = sum(w2) / len(w2) / 12
    supported = min(run_rate, w2_avg)
    variance = (stated - supported) / supported * 100
    return {
        "result": "fail" if variance > tolerance_pct else "pass",
        "stated_monthly": round(stated, 2),
        "paystub_run_rate_monthly": round(run_rate, 2),
        "w2_average_monthly": round(w2_avg, 2),
        "supported_monthly": round(supported, 2),
        "variance_pct": round(variance, 2),
        "tolerance_pct": tolerance_pct,
        "basis": "paystub" if run_rate <= w2_avg else "w2_average",
    }
