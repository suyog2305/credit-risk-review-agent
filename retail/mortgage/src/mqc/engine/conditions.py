"""A small, safe condition language for catalogue entries, so most tests are config, not code.

A condition is {left, op, right, ...}. Operands are references or literals:
  tape.<field>    a loan fact (tape row plus derived fields)
  doc.<field>     a value the model extracted from the documents, with a citation
  policy.<key>    a value from the policy version in force
  docs            the list of document types in the file (for presence checks)
  anything else   a literal (number, text, list, true/false)

A test has `applies_when` (all true, or the test is not applicable) and `require`
(all true, or the test fails). A requirement can carry its own `when` list, checked first. A missing value makes the result needs_review, never a pass.
No code is evaluated: only the operators registered below exist.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from mqc.engine.registry import Registry

OPS: Registry = Registry("condition operator")


class MissingValue(Exception):
    def __init__(self, ref: str):
        super().__init__(ref)
        self.ref = ref


# ---- value parsing ------------------------------------------------------------------------------

def to_number(v):
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace("$", "").replace(",", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def to_date(v):
    if v in (None, ""):
        return None
    if isinstance(v, date):
        return v
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(v))
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def to_text(v):
    return None if v is None else re.sub(r"\s+", " ", str(v)).strip().lower()


def business_days_between(a: date, b: date) -> int:
    """Business days from a to b (Mon to Fri; holidays are a later calendar file)."""
    sign = 1 if b >= a else -1
    lo, hi = (a, b) if b >= a else (b, a)
    n, d = 0, lo
    while d < hi:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return sign * n


# ---- operators ----------------------------------------------------------------------------------

def _num_pair(l, r):
    a, b = to_number(l), to_number(r)
    if a is None or b is None:
        raise MissingValue("number")
    return a, b


@OPS.register("==")
def _eq(l, r, c):
    a, b = to_number(l), to_number(r)
    return a == b if a is not None and b is not None else to_text(l) == to_text(r)
@OPS.register("!=")
def _ne(l, r, c): return not _eq(l, r, c)
@OPS.register("<")
def _lt(l, r, c): a, b = _num_pair(l, r); return a < b
@OPS.register("<=")
def _le(l, r, c): a, b = _num_pair(l, r); return a <= b
@OPS.register(">")
def _gt(l, r, c): a, b = _num_pair(l, r); return a > b
@OPS.register(">=")
def _ge(l, r, c): a, b = _num_pair(l, r); return a >= b
@OPS.register("in")
def _in(l, r, c): return to_text(l) in [to_text(x) for x in r]
@OPS.register("not_in")
def _nin(l, r, c): return not _in(l, r, c)
@OPS.register("starts_with_any")
def _sw(l, r, c): return any(to_text(l).startswith(to_text(x)) for x in r)
@OPS.register("contains")
def _contains(l, r, c):
    if isinstance(l, (list, tuple, set)):
        return to_text(r) in [to_text(x) for x in l]
    return to_text(r) in to_text(l)
@OPS.register("contains_all")
def _contains_all(l, r, c): return all(_contains(l, x, c) for x in r)


@OPS.register("within_pct")
def _within_pct(l, r, c):
    a, b = _num_pair(l, r)
    return abs(a - b) <= abs(b) * float(c.get("pct", 0)) / 100 + 1e-9


@OPS.register("within_abs")
def _within_abs(l, r, c):
    a, b = _num_pair(l, r)
    return abs(a - b) <= float(c.get("abs", 0)) + 1e-9


def _dates(l, r):
    a, b = to_date(l), to_date(r)
    if a is None or b is None:
        raise MissingValue("date")
    return a, b


@OPS.register("on_or_before")
def _oob(l, r, c): a, b = _dates(l, r); return a <= b
@OPS.register("before")
def _before(l, r, c): a, b = _dates(l, r); return a < b
@OPS.register("on_or_after")
def _ooa(l, r, c): a, b = _dates(l, r); return a >= b
@OPS.register("days_before_at_most")
def _dbam(l, r, c):
    """left is no more than `days` calendar days before right (and not after it)."""
    a, b = _dates(l, r)
    return 0 <= (b - a).days <= int(c["days"])
@OPS.register("business_days_before_at_least")
def _bdbal(l, r, c):
    a, b = _dates(l, r)
    return business_days_between(a, b) >= int(c["days"])
@OPS.register("business_days_before_at_most")
def _bdbam(l, r, c):
    a, b = _dates(l, r)
    return 0 <= business_days_between(a, b) <= int(c["days"])
def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m, day)
        except ValueError:
            continue
    raise ValueError(d)


@OPS.register("months_before_at_most")
def _mbam(l, r, c):
    """left is on or before right, and right is no more than `months` months after left."""
    a, b = _dates(l, r)
    return a <= b <= add_months(a, int(c["months"]))


@OPS.register("is_true")
def _true(l, r, c): return to_text(l) in ("y", "yes", "true", "1", "signed", "present")
@OPS.register("is_false")
def _false(l, r, c): return not _true(l, r, c)
@OPS.register("not_null")
def _nn(l, r, c): return l not in (None, "")
@OPS.register("is_null")
def _isnull(l, r, c): return l in (None, "")


# ---- evaluation ---------------------------------------------------------------------------------

_NULL_OK = {"not_null", "is_null"}


def resolve(ref, env: dict):
    if isinstance(ref, str):
        for prefix in ("tape.", "doc.", "policy."):
            if ref.startswith(prefix):
                return env[prefix[:-1]].get(ref[len(prefix):])
        if ref == "docs":
            return env.get("docs", [])
    return ref


def check(cond: dict, env: dict) -> tuple[bool, dict]:
    op = cond["op"]
    l, r = resolve(cond["left"], env), resolve(cond.get("right"), env)
    if op not in _NULL_OK:
        for ref, val in ((cond["left"], l), (cond.get("right"), r)):
            if val in (None, "") and isinstance(ref, str) and ref.split(".")[0] in ("tape", "doc", "policy"):
                raise MissingValue(ref)
    ok = OPS.get(op)(l, r, cond)
    return bool(ok), {str(cond["left"]): l, **({str(cond["right"]): r} if "right" in cond else {})}


def evaluate(applies_when: list[dict], require: list[dict], env: dict) -> tuple[str, str, dict]:
    """Returns (outcome, message, values)."""
    values: dict = {}
    try:
        for c in applies_when or []:
            ok, v = check(c, env)
            values.update(v)
            if not ok:
                return "not_applicable", c.get("say_na") or f"not applicable ({_describe(c)})", values
        failed = []
        for c in require or []:
            if c.get("when") and not all(check(w, env)[0] for w in c["when"]):
                continue                    # this requirement only applies in some cases
            ok, v = check(c, env)
            values.update(v)
            if not ok:
                failed.append(c.get("say") or _describe(c))
    except MissingValue as e:
        return "needs_review", f"missing value: {e.ref}", values
    if failed:
        return "fail", "; ".join(failed), values
    return "pass", "all conditions met", values


def _describe(c: dict) -> str:
    extra = "".join(f" {k}={c[k]}" for k in ("pct", "abs", "days", "months") if k in c)
    return f"{c['left']} {c['op']} {c.get('right', '')}{extra}".strip()
