"""An adapter knows one storage type. Tools talk to adapters, never to storage directly.

Adapters only have read methods. There is no write or delete, so no prompt can change data.
"""
from __future__ import annotations

from typing import Protocol


class LoanSource(Protocol):
    def sample_loans(self) -> list[str]: ...
    def loan_row(self, loan_id: str) -> dict | None: ...
    def document_index(self, loan_id: str) -> list[dict]: ...
    def page_texts(self, loan_id: str, doc_id: str) -> list[str]: ...
