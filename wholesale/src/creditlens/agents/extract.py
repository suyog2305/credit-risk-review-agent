"""Extraction node: LLM reads the documents and returns cited values; the verifier decides what stands.

Bounded retry (architecture section 4): after a verification failure, re-ask only for the failed
fields, up to 2 retries. Fields that still fail are set to "citation not verified" and reported
in citation_failures, which feeds gate G-CIT.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from creditlens.agents.audit import audit_entry
from creditlens.agents.citations import assemble, check_fields
from creditlens.agents.llm import LLMClient
from creditlens.agents.prompts import EXTRACT_RETRY_NOTE, EXTRACT_SYSTEM
from creditlens.agents.schemas import ExtractOut
from creditlens.models import LoanFacts

MAX_RETRIES = 2


class ExtractionResult(BaseModel):
    facts: LoanFacts
    citation_failures: list[str] = Field(default_factory=list)
    attempts: int = 0
    audit: dict = Field(default_factory=dict)


def render_documents(pages: dict[str, list[str]]) -> str:
    """Document text with headers the model must cite against, e.g. '=== Loan Presentation | page 1 ==='."""
    parts = []
    for doc, page_texts in pages.items():
        for number, text in enumerate(page_texts, start=1):
            parts.append(f"=== {doc} | page {number} ===\n{text}")
    return "\n\n".join(parts)


def extract_once(client: LLMClient, pages: dict[str, list[str]], retry_failures: dict[str, str] | None = None) -> ExtractOut:
    system = EXTRACT_SYSTEM
    if retry_failures:
        listed = "\n".join(f"- {name}: {reason}" for name, reason in retry_failures.items())
        system = f"{EXTRACT_SYSTEM}\n\n{EXTRACT_RETRY_NOTE.format(failures=listed)}"
    return client.structured(ExtractOut, system, render_documents(pages))


def extract_verified(client: LLMClient, pages: dict[str, list[str]], max_retries: int = MAX_RETRIES) -> ExtractionResult:
    all_names = set(ExtractOut.model_fields)
    accepted = {}
    pending = set(all_names)
    failures: dict[str, str] = {}
    attempts = 0
    for attempts in range(1, max_retries + 2):  # first attempt plus up to max_retries retries
        out = extract_once(client, pages, retry_failures=failures or None)
        fields, failures = check_fields(out, pages, names=pending)
        accepted.update({name: value for name, value in fields.items() if name not in failures})
        pending = set(failures)
        if not pending:
            break

    # Anything still unverified is recorded as such, not guessed
    for name in pending:
        accepted[name] = fields[name]
    facts = assemble(accepted)
    citation_failures = sorted(pending)
    audit = audit_entry(
        "extract", client,
        inputs=render_documents(pages),
        summary=f"attempts={attempts}; verified={len(all_names) - len(citation_failures)}; unverified={citation_failures}",
    )
    return ExtractionResult(facts=facts, citation_failures=citation_failures, attempts=attempts, audit=audit)
