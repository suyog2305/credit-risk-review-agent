"""Loan facts: the tape row plus derived fields that sample rules and checks use by name.

A new derived field is a registered function; nothing else changes.
"""
from __future__ import annotations

from datetime import date

from mqc.engine.registry import FACTS


def _d(v) -> date | None:
    if v in (None, ""):
        return None
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


@FACTS.register("fico")
def _fico(row, ctx):
    return row.get("fico_refresh") or row.get("fico_original")


@FACTS.register("bal_k")
def _bal_k(row, ctx):
    upb = row.get("current_upb")
    return None if upb is None else int(round(float(upb) / 1000))


@FACTS.register("util")
def _util(row, ctx):
    u = row.get("utilization_pct")
    return None if u in (None, "") else int(round(float(u) * 100))


@FACTS.register("dpd_late")
def _dpd_late(row, ctx):
    dpd = row.get("dpd") or 0
    return dpd if dpd > 0 else None


@FACTS.register("months_on_book")
def _mob(row, ctx):
    note, asof = _d(row.get("note_date")), _d(row.get("tape_as_of_date")) or ctx.get("review_date")
    if not note or not asof:
        return None
    return (asof.year - note.year) * 12 + (asof.month - note.month) - (1 if asof.day < note.day else 0)


@FACTS.register("line_or_amount")
def _line_or_amount(row, ctx):
    return row.get("credit_limit") or row.get("original_amount")


def loan_facts(row: dict, ctx: dict | None = None) -> dict:
    ctx = ctx or {}
    facts = dict(row)
    for name in FACTS.names():
        facts[name] = FACTS.get(name)(row, ctx)
    return facts
