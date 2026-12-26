"""Rule checks. Each is a small plain-code function registered by name and used by catalogue entries.

Contract (enforced by the shared contract test):
  fn(facts: dict, policy: dict, params: dict) -> CheckOutcome
  - outcome is pass, fail, not_applicable or needs_review (an input is missing)
  - values lists every field value the decision used, so the finding can be explained
  - no side effects, no I/O, same inputs give the same outcome
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Outcome = Literal["pass", "fail", "not_applicable", "needs_review"]


@dataclass
class CheckOutcome:
    outcome: Outcome
    message: str
    values: dict = field(default_factory=dict)


def missing(facts: dict, names: list[str]) -> list[str]:
    return [n for n in names if facts.get(n) in (None, "")]


from mqc.engine.checks import tape  # noqa: E402,F401  (registers the tape checks)
