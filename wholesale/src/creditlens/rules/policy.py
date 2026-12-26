"""Policy lookups. Every limit comes from config/policy.yaml; nothing is hard-coded here."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel

from creditlens.models import CollateralType, PropertyType, Recourse

POLICY_PATH = Path(__file__).resolve().parents[3] / "config" / "policy.yaml"


@lru_cache(maxsize=None)
def load_policy(path: str | None = None) -> dict:
    """Parse the policy file once. Callers must treat the result as read-only."""
    with open(path or POLICY_PATH, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


class PropertyLimits(BaseModel):
    label: str
    max_ltv: float
    min_dscr: float
    max_term_yrs: float
    max_amort_yrs: float
    benchmark_only: bool


def property_limits(property_type: PropertyType, recourse: Recourse) -> PropertyLimits:
    """Limits for a property type under the selected recourse basis."""
    row = load_policy()["property_grid"][property_type.value]
    basis = row["recourse" if recourse is Recourse.RECOURSE else "non_recourse"]
    return PropertyLimits(
        label=row["label"],
        max_ltv=basis["max_ltv"],
        min_dscr=basis["min_dscr"],
        max_term_yrs=row["max_term_yrs"],
        max_amort_yrs=row["max_amort_yrs"],
        benchmark_only=row["benchmark_only"],
    )


def supervisory_ltv_limit(collateral_type: CollateralType) -> float:
    return load_policy()["supervisory_ltv"][collateral_type.value]


def section5_param(name: str) -> float:
    return load_policy()["section5"][name]


def rubric_param(name: str):
    return load_policy()["rubric"][name]


def grade_scale() -> list[dict]:
    return load_policy()["grade_scale"]


def grade_ordinal(label: str | None) -> int | None:
    """Ordinal for a grade label on the scale, or None if the label is not on it."""
    if label is None:
        return None
    for row in grade_scale():
        if row["grade"] == label:
            return row["ordinal"]
    return None


def grade_label(ordinal: int) -> str:
    for row in grade_scale():
        if row["ordinal"] == ordinal:
            return row["grade"]
    raise KeyError(f"no grade with ordinal {ordinal}")


def override_reason_codes() -> list[str]:
    return load_policy()["override_reason_codes"]


def tier_thresholds() -> dict:
    return load_policy()["tier"]
