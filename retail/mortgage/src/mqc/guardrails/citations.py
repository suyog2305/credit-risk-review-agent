"""Citation guardrail: every citation must point at a real page, and the quoted words
must actually appear on that page. A finding with a failed citation is thrown out."""
from __future__ import annotations

import re


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def check(citation: dict, pages: dict[tuple[str, int], str]) -> tuple[bool, str]:
    key = (citation.get("doc_id"), citation.get("page"))
    if key not in pages:
        return False, f"page {key[1]} of {key[0]} does not exist in what the tools returned"
    quote = _norm(citation.get("quote", ""))
    if len(quote) < 8:
        return False, "quote is missing or too short to check"
    if quote not in _norm(pages[key]):
        return False, f"quoted words not found on {key[0]} page {key[1]}"
    return True, "ok"


def check_all(citations: list[dict], pages) -> list[tuple[dict, str]]:
    """Returns the citations that fail, with the reason."""
    return [(c, why) for c in citations for ok, why in [check(c, pages)] if not ok]
