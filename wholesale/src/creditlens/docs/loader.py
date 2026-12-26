"""Pass 0 intake: load each case document, check it is legible, and decide whether the run can continue.

Architecture node 1 (intake) and node 2 (pass0). Deterministic, no LLM.

- A document is LOADED when it opens and has a usable text layer.
- Legibility: enough text, and mostly plain ASCII. Scanned (no text layer) or garbled
  text fails. Garbled text is the main OCR risk.
- Pass 0 BLOCKS the run if any rating-determinative document is missing, unreadable or
  illegible. Supporting documents only log an evidence gap; they never block, and a
  missing document never lowers the rating by itself (non-negotiable rule 3).
"""

from __future__ import annotations

import string
from pathlib import Path
from typing import Literal

import pdfplumber
from pydantic import BaseModel, Field

from creditlens.docs.doc_names import DOC_FILES, RATING_DETERMINATIVE

MIN_USABLE_CHARS = 20
MIN_ASCII_SHARE = 0.9
_ASCII = set(string.printable)


class DocRecord(BaseModel):
    doc: str
    status: Literal["LOADED", "MISSING", "UNREADABLE"]
    legible: bool
    reason: str = ""
    pages: list[str] = Field(default_factory=list)   # page text, index 0 = page 1


class Pass0Result(BaseModel):
    blocked: bool
    blocking: list[str] = Field(default_factory=list)


def legibility(pages: list[str]) -> tuple[bool, str]:
    """Return (legible, reason). Reason is empty when legible."""
    if not pages:
        return False, "no pages"
    text = "".join(pages)
    non_ws = [ch for ch in text if not ch.isspace()]
    if len(non_ws) < MIN_USABLE_CHARS:
        return False, "no usable text layer (scanned or image-only)"
    ascii_share = sum(ch in _ASCII for ch in non_ws) / len(non_ws)
    if ascii_share < MIN_ASCII_SHARE:
        return False, "garbled text layer"
    return True, ""


def load_document(path: Path, doc: str) -> DocRecord:
    if not path.exists():
        return DocRecord(doc=doc, status="MISSING", legible=False, reason="not provided")
    try:
        with pdfplumber.open(path) as pdf:
            pages = [page.extract_text() or "" for page in pdf.pages]
    except Exception as exc:  # encrypted, corrupt or otherwise unreadable
        return DocRecord(doc=doc, status="UNREADABLE", legible=False,
                         reason=f"cannot open ({type(exc).__name__})")
    legible, reason = legibility(pages)
    return DocRecord(doc=doc, status="LOADED", legible=legible, reason=reason, pages=pages)


def load_case(case_dir: Path) -> dict[str, DocRecord]:
    """Load every known document for a case. Absent files are reported as MISSING."""
    return {doc: load_document(case_dir / filename, doc) for doc, filename in DOC_FILES.items()}


def access_log(records: dict[str, DocRecord]) -> list[dict]:
    """One entry per document, as the architecture's access_log requires."""
    return [
        {"doc": rec.doc, "status": rec.status, "legible": rec.legible,
         "rating_determinative": rec.doc in RATING_DETERMINATIVE, "reason": rec.reason}
        for rec in records.values()
    ]


def pass0_from_log(log: list[dict]) -> Pass0Result:
    """Pass 0 decision from the access log. The graph uses this, since state holds the log, not the records."""
    blocking = []
    for entry in sorted(log, key=lambda e: e["doc"]):
        if entry["rating_determinative"] and (entry["status"] != "LOADED" or not entry["legible"]):
            blocking.append(f"{entry['doc']}: {entry['reason'] or entry['status'].lower()}")
    return Pass0Result(blocked=bool(blocking), blocking=blocking)


def pass0(records: dict[str, DocRecord]) -> Pass0Result:
    return pass0_from_log(access_log(records))
