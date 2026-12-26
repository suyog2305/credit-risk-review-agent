"""Runs rule tests from the catalogue in plain code. Severity and category come from the catalogue,
never from the check, so a check can't make up how serious a failure is."""
from __future__ import annotations

from mqc.engine import checks  # noqa: F401  (registers the built-in checks)
from mqc.engine.models import PolicyVersion, TestEntry
from mqc.engine.registry import CHECKS


def run_rule(test: TestEntry, facts: dict, policy: PolicyVersion) -> dict:
    try:
        res = CHECKS.get(test.check)(facts, policy.values, test.params)
        outcome, message, values = res.outcome, res.message, res.values
    except Exception as e:  # a broken check never passes a loan; it goes to a person
        outcome, message, values = "needs_review", f"check error: {type(e).__name__}: {e}", {}
    return {"test_id": test.id, "test_version": test.version, "test_type": "rule", "outcome": outcome,
            "severity": test.severity, "category": test.category, "subcategory": test.subcategory,
            "message": message, "values": values, "policy_version": policy.version}
