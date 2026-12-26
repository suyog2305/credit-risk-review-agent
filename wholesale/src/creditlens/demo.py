"""View helpers for the Streamlit demo. No Streamlit import here, so these are unit-tested directly.

The app renders what these functions return; the graph remains the only place decisions are made.
"""

from __future__ import annotations

from pathlib import Path

from creditlens.models import LoanFacts
from creditlens.rules.policy import grade_scale, override_reason_codes

SYNTHETIC_DIR = Path(__file__).resolve().parents[2] / "data" / "synthetic"
RUNS_DIR = Path(__file__).resolve().parents[2] / "data" / "runs"

PROPERTY_CHOICES = ["multifamily", "retail_anchored", "office", "industrial", "hotel", "special_purpose"]
RECOURSE_CHOICES = ["recourse", "non_recourse"]
COLLATERAL_CHOICES = ["raw_land", "land_development", "construction_commercial_multifamily", "improved_property"]
STAGE_CHOICES = ["stabilized", "lease_up", "construction", "workout"]


def list_cases(synthetic_dir: Path = SYNTHETIC_DIR) -> list[str]:
    """Case folders that contain a case.json, sorted by id."""
    if not synthetic_dir.exists():
        return []
    return sorted(p.name for p in synthetic_dir.iterdir() if (p / "case.json").exists())


def grade_options() -> list[str]:
    return [row["grade"] for row in grade_scale()]


def reason_code_options() -> list[str]:
    return [""] + override_reason_codes()


def fact_rows(facts: LoanFacts | None) -> list[dict]:
    """One row per fact for the citation table. Missing facts keep their reason, never a guessed value."""
    if facts is None:
        return []
    rows = []
    for name in type(facts).model_fields:
        field = getattr(facts, name)
        citation = field.citation
        rows.append({
            "field": name,
            "value": "" if field.value is None else field.value,
            "document": citation.doc if citation else "",
            "page": citation.page if citation else None,
            "quote": citation.quote if citation else "",
            "missing_reason": "" if field.value is not None else (field.reason_if_missing or ""),
        })
    return rows


def gate_rows(gates: list[dict]) -> list[dict]:
    return [{"gate": g["id"], "name": g["name"], "status": g["status"], "message": g["message"]} for g in gates]


def section5_rows(tests: list[dict]) -> list[dict]:
    return [{"test": t["test"], "actual": t.get("actual"), "limit": t.get("limit"),
             "result": t.get("result"), "exception": t.get("exception_id") or ""} for t in tests if t.get("result")]


def pause_title(payload: dict) -> str:
    if payload.get("kind") == "escalate":
        return "Reviewer input needed before rating"
    return "Human review: confirm the grade and sign off"


def can_finalize(open_gates: int, approved: bool) -> bool:
    return approved and open_gates == 0


def run_paths(case_id: str, runs_dir: Path = RUNS_DIR) -> dict[str, Path]:
    """Files written by the export node. Only present after the review reaches export."""
    folder = runs_dir / case_id
    return {name: folder / name for name in ("linesheet.xlsx", "audit.json", "review.json")}
