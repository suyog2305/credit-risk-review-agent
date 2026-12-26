"""Citation verifier (non-negotiable rule 1). Deterministic: no LLM.

A populated figure is accepted only if all of these hold:
- the cited document exists and the page is in range;
- the quote appears verbatim on that page (whitespace-insensitive, case-insensitive);
- the figure is in the quote: a number for numeric fields, Yes/No for flags, text for grades.

Anything that fails is nulled and reported as "citation not verified". It is never
silently repaired. The failing field names feed gate G-CIT.
"""

from __future__ import annotations

import math
import re

from creditlens.models import Citation, ExtractedField, LoanFacts, Stage, StageInputs
from creditlens.agents.schemas import CitedValue, ExtractOut

BOOL_FIELDS = frozenset({
    "nonaccrual", "declining_or_stale_or_elevated", "recovery_path",
    "recovery_improbable", "support_demonstrated", "on_plan",
})
TEXT_FIELDS = frozenset({"bank_grade"})
NUMBER_RE = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
FLAG_RE = re.compile(r"\b(yes|no)\b", re.IGNORECASE)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def coerce(field: str, raw) -> float | bool | str | None:
    """Turn the model's raw value into the type the field expects. None if it cannot be read."""
    if raw is None:
        return None
    if field in BOOL_FIELDS:
        if isinstance(raw, bool):
            return raw
        text = str(raw).strip().lower()
        if text in ("yes", "true"):
            return True
        if text in ("no", "false"):
            return False
        return None
    if field in TEXT_FIELDS:
        return str(raw).strip() or None
    try:
        number = float(str(raw).replace(",", "").replace("$", "").strip())
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def verify_field(field: str, cited: CitedValue, pages: dict[str, list[str]]) -> ExtractedField | str:
    """Return a verified ExtractedField, or the reason it failed."""
    if cited.doc not in pages:
        return "unknown document"
    page_texts = pages[cited.doc]
    if cited.page is None or not 1 <= cited.page <= len(page_texts):
        return "page out of range"
    if not cited.quote or not cited.quote.strip():
        return "no quote"
    if _norm(cited.quote) not in _norm(page_texts[cited.page - 1]):
        return "quote not found on cited page"

    value = coerce(field, cited.value)
    if value is None:
        return "value not readable"
    quote = cited.quote
    if field in BOOL_FIELDS:
        flags = {m.lower() for m in FLAG_RE.findall(quote)}
        if ("yes" if value else "no") not in flags:
            return "flag not in quote"
    elif field in TEXT_FIELDS:
        if _norm(str(value)) not in _norm(quote):
            return "grade not in quote"
    else:
        numbers = [float(n.replace(",", "")) for n in NUMBER_RE.findall(quote)]
        if not any(math.isclose(n, value, rel_tol=1e-6, abs_tol=1e-6) for n in numbers):
            return "figure not in quote"

    return ExtractedField(
        value=value,
        citation=Citation(doc=cited.doc, page=cited.page, quote=cited.quote),
    )


def check_fields(
    out: ExtractOut, pages: dict[str, list[str]], names: set[str] | None = None
) -> tuple[dict[str, ExtractedField], dict[str, str]]:
    """Verify the named fields (default: all). Returns (fields, failures as name -> reason)."""
    fields: dict[str, ExtractedField] = {}
    failures: dict[str, str] = {}
    for name in type(out).model_fields:
        if names is not None and name not in names:
            continue
        cited: CitedValue = getattr(out, name)
        if cited.value is None and cited.quote is None:
            fields[name] = ExtractedField(reason_if_missing="Not stated")
            continue
        result = verify_field(name, cited, pages)
        if isinstance(result, str):
            failures[name] = result
            fields[name] = ExtractedField(reason_if_missing="citation not verified")
        else:
            fields[name] = result
    return fields, failures


def assemble(fields: dict[str, ExtractedField]) -> LoanFacts:
    missing = set(LoanFacts.model_fields) - set(fields)
    if missing:
        raise ValueError(f"fields not assembled: {sorted(missing)}")
    return LoanFacts(**fields)


def stage_from_facts(facts: LoanFacts, stage: Stage | None) -> StageInputs:
    """Derive StageInputs from cited facts in code. The model never sets carried or stabilized DSCR."""
    reserve = facts.interest_reserve_months.value
    return StageInputs(
        stage=stage,
        on_plan=facts.on_plan.value,
        # Carried means reserve months >= 12. The IO-period route is not in the fact set yet.
        carried=None if reserve is None else reserve >= 12,
        stabilized_dscr=facts.stabilized_dscr.value,
    )
