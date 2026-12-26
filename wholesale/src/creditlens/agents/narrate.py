"""Narrate node: LLM drafts the six client sections from client-safe facts only.

The facts sent to the model leave out the verification tier, rule numbers and exception codes,
because client text must never mention them (non-negotiable rule 9).
"""

from __future__ import annotations

import json

from pydantic import BaseModel, Field

from creditlens.agents.audit import audit_entry
from creditlens.agents.llm import LLMClient
from creditlens.agents.prompts import NARRATE_SYSTEM
from creditlens.agents.schemas import NarrativeOut
from creditlens.models import LoanFacts, RulesResults, Selectors
from creditlens.rules.policy import load_policy, rubric_param

SECTIONS = ["overview", "financial_performance", "collateral_guaranty",
            "policy_exceptions", "rating_validation", "conclusion"]

SECTION_GUIDE = """Write these six sections, in this order, as the JSON fields named below.
- overview: the relationship, facility, exposure and purpose of this review.
- financial_performance: NOI, debt service and DSCR, stating the basis used.
- collateral_guaranty: appraised value, LTV, collateral coverage and guarantor liquidity.
- policy_exceptions: each exception with its severity in plain words, or say that none were found.
- rating_validation: open with the property type, its basis (recourse or non-recourse) and the governing test; explain why the rating holds.
- conclusion: relationship and exposure, the weakness, offsetting support, the Substandard versus Special Mention boundary, recommended actions, and the risk grade and rating action, stated once here."""

SEVERITY_WORDS = {"H": "high", "M": "medium", "L": "low"}


class NarrateResult(BaseModel):
    narrative: dict[str, str] = Field(default_factory=dict)
    audit: dict = Field(default_factory=dict)


def _basis_words(basis: str) -> str:
    return "stabilized basis" if basis.startswith("stabilized") else "trailing basis"


def _action_words(action: str | None) -> str | None:
    if action is None:
        return None
    if action == "CONCUR":
        return "concur"
    word, _, count = action.partition(" ")
    return f"{word.lower()} of {count} notches" if count != "1" else f"{word.lower()} of 1 notch"


def _action_notches(action: str | None) -> int | None:
    """Notch count as a number, so the narrative can cite it and the number check can verify it."""
    if action is None or action == "CONCUR":
        return 0 if action == "CONCUR" else None
    return int(action.partition(" ")[2])


AMOUNT_FIELDS = ["commitment", "outstanding", "total_liens", "appraised_value", "nrv",
                 "gross_revenue", "vacancy", "opex", "guarantor_liquidity"]


def client_facts(results: RulesResults, selectors: Selectors | None, facts: LoanFacts | None = None) -> dict:
    """The only facts the narrator sees. No tier, rule numbers or exception codes."""
    label = None
    recourse = None
    if selectors and selectors.property_type:
        label = load_policy()["property_grid"][selectors.property_type.value]["label"]
    if selectors and selectors.recourse:
        recourse = "Recourse" if selectors.recourse.value == "recourse" else "Non-recourse"
    # Cited amounts the narrative may state, in $000. Only printed or verified figures appear here.
    amounts = {}
    if facts is not None:
        for name in AMOUNT_FIELDS:
            value = getattr(facts, name).value
            if value is not None:
                amounts[name] = value
    r = results.ratios
    return {
        "property_type": label,
        "recourse_basis": recourse,
        "amounts_000": amounts,
        "dscr_basis": _basis_words(r.governing_basis),
        "ratios": {
            "trailing_dscr": r.trailing_dscr, "governing_dscr": r.governing_dscr,
            "noi": r.noi, "annual_debt_service": r.annual_debt_service,
            "ltv": r.ltv, "supervisory_ltv": r.supervisory_ltv,
            "collateral_coverage": r.collateral_coverage,
            "guarantor_liquidity_ratio": r.guarantor_liquidity_ratio, "debt_yield": r.debt_yield,
        },
        "policy_minimums": {
            "minimum_collateral_coverage": rubric_param("min_collateral_coverage"),
            "minimum_guarantor_liquidity": rubric_param("min_guarantor_liquidity"),
        },
        "tests": [
            {"test": t.test, "actual": t.actual, "limit": t.limit, "result": t.result}
            for t in results.tests if t.result
        ],
        "policy_exceptions": [
            {"description": f.label, "severity": SEVERITY_WORDS.get(f.severity or "", "unassessed")}
            for f in results.findings
        ],
        "baseline_grade": results.rubric.baseline_label,
        "reviewer_grade": results.reviewer_grade,
        "rating_action": _action_words(results.rating_action),
        "rating_action_notches": _action_notches(results.rating_action),
    }


TEST_NAMES = {
    "LTV vs property max": "loan-to-value against the property maximum",
    "Supervisory LTV": "supervisory loan-to-value",
    "Governing DSCR vs min": "debt service coverage against the minimum",
    "Term vs max": "loan term against the maximum",
    "Amortization vs max": "amortization period against the maximum",
    "Post-distribution DSCR": "post-distribution coverage",
    "Debt yield": "debt yield",
}
TEST_UNITS = {
    "LTV vs property max": "pct", "Supervisory LTV": "pct", "Debt yield": "pct",
    "Governing DSCR vs min": "x", "Post-distribution DSCR": "x",
    "Term vs max": "years", "Amortization vs max": "years",
}
OUTCOME_WORDS = {
    "PASS": "meets the limit",
    "EXCEPTION": "is outside the limit",
    "MONITOR": "is flagged for monitoring",
    "N/A": "does not apply",
    "": "was not tested",
}


def display_value(kind: str, value: float) -> str:
    """Format a figure the way a credit memo prints it. Formatting is done here, never by the model."""
    if kind == "pct":
        return f"{value * 100:.1f}%"
    if kind == "x":
        return f"{value:.2f}x"
    if kind == "years":
        return f"{value:g} years"
    if kind == "money":
        return f"${value:,.0f} thousand"
    raise ValueError(kind)


def narrator_facts(results: RulesResults, selectors: Selectors | None, facts: LoanFacts | None = None) -> dict:
    """The payload the narrator sees: display strings and plain words only. No raw decimals, codes or field names.

    The number gate still checks against client_facts, the numeric payload, so a displayed figure must round from a real value.
    """
    numeric = client_facts(results, selectors, facts)
    r = numeric["ratios"]
    ratio_kinds = {
        "trailing_dscr": "x", "governing_dscr": "x", "ltv": "pct", "supervisory_ltv": "pct",
        "collateral_coverage": "x", "guarantor_liquidity_ratio": "pct", "debt_yield": "pct",
        "noi": "money", "annual_debt_service": "money",
    }
    ratios = {name: display_value(kind, r[name]) for name, kind in ratio_kinds.items() if r[name] is not None}
    tests = []
    for t in numeric["tests"]:
        kind = TEST_UNITS[t["test"]]
        row = {"test": TEST_NAMES[t["test"]], "outcome": OUTCOME_WORDS[t["result"]]}
        if t["actual"] is not None:
            row["actual"] = display_value(kind, t["actual"])
        if t["limit"] is not None:
            row["limit"] = display_value(kind, t["limit"])
        tests.append(row)
    minimums = numeric["policy_minimums"]
    return {
        "property_type": numeric["property_type"],
        "recourse_basis": numeric["recourse_basis"],
        "dscr_basis": numeric["dscr_basis"],
        "amounts": {name: display_value("money", v) for name, v in numeric["amounts_000"].items()},
        "ratios": ratios,
        "policy_minimums": {
            "minimum collateral coverage": display_value("x", minimums["minimum_collateral_coverage"]),
            "minimum guarantor liquidity": display_value("pct", minimums["minimum_guarantor_liquidity"]),
        },
        "tests": tests,
        "policy_exceptions": numeric["policy_exceptions"],
        "reviewer_grade": numeric["reviewer_grade"],
        "rating_action": numeric["rating_action"],
    }


def narrate(client: LLMClient, results: RulesResults, selectors: Selectors | None,
            facts: LoanFacts | None = None) -> NarrateResult:
    payload = narrator_facts(results, selectors, facts)
    user = f"FACTS (JSON):\n{json.dumps(payload, indent=2)}\n\n{SECTION_GUIDE}"
    out: NarrativeOut = client.structured(NarrativeOut, NARRATE_SYSTEM, user)
    narrative = out.model_dump()
    return NarrateResult(
        narrative=narrative,
        audit=audit_entry("narrate", client, inputs=user,
                          summary=f"sections={len([s for s in narrative.values() if s.strip()])}"),
    )
