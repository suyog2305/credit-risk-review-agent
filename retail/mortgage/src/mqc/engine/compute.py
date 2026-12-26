"""Named calculations a catalogue entry can ask for after extraction (plain code, never the model)."""
from __future__ import annotations

from mqc.engine.conditions import to_number
from mqc.engine.registry import Registry

COMPUTE: Registry = Registry("computed value")
PERIODS = {"weekly": 52, "biweekly": 26, "semi-monthly": 24, "semimonthly": 24, "monthly": 12}


@COMPUTE.register("income_run_rate")
def income_run_rate(base_pay, frequency):
    b = to_number(base_pay)
    per = PERIODS.get(str(frequency or "").strip().lower())
    return None if b is None or per is None else round(b * per / 12, 2)


@COMPUTE.register("pct_of")
def pct_of(part, whole):
    a, b = to_number(part), to_number(whole)
    return None if a is None or not b else round(a / b * 100, 2)


@COMPUTE.register("sum")
def total(*vals):
    nums = [to_number(v) for v in vals]
    return None if any(n is None for n in nums) else round(sum(nums), 2)


@COMPUTE.register("minus")
def minus(a, b):
    x, y = to_number(a), to_number(b)
    return None if x is None or y is None else round(x - y, 2)


@COMPUTE.register("months_of")
def months_of(amount, monthly):
    a, m = to_number(amount), to_number(monthly)
    return None if a is None or not m else round(a / m, 2)


@COMPUTE.register("max_history_code_before")
def max_history_code_before(history, start_month, before_date):
    """Highest delinquency code in a 12-month history (oldest first, starting start_month) for month-ends
    strictly before before_date. Codes: 0 current, 1 30-59, 2 60-89, 3 90-119, 4 120+ days past due."""
    from datetime import date

    from mqc.engine.conditions import to_date
    h, cut, s = str(history or ""), to_date(before_date), to_date(start_month)
    if not h or cut is None or s is None:
        return None
    best = None
    for i, ch in enumerate(h):
        y, m = divmod(s.month - 1 + i, 12)
        month_end = date(s.year + y + (1 if m == 11 else 0), 1 if m == 11 else m + 2, 1)
        if month_end <= cut and ch.isdigit():
            best = max(best or 0, int(ch))
    return best
