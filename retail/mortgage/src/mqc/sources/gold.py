"""Gold adapter: reads the gold layer that the pipeline builds, from any blob store.

Layout (same locally and in Azure):
  sample.yaml                                   the review sample
  loans/<loan_id>/loan.json                     tape and servicing fields, no borrower contact details
  loans/<loan_id>/documents/index.json          document register
  loans/<loan_id>/documents/<doc_id>.pages.json page text, one entry per page
"""
from __future__ import annotations

import json

import yaml


class GoldSource:
    def __init__(self, blobs):
        self.blobs = blobs

    def sample_loans(self) -> list[str]:
        return yaml.safe_load(self.blobs.read_text("sample.yaml"))["loans"]

    def loan_row(self, loan_id: str) -> dict | None:
        name = f"loans/{loan_id}/loan.json"
        return json.loads(self.blobs.read_text(name)) if self.blobs.exists(name) else None

    def document_index(self, loan_id: str) -> list[dict]:
        name = f"loans/{loan_id}/documents/index.json"
        return json.loads(self.blobs.read_text(name))["documents"] if self.blobs.exists(name) else []

    def page_texts(self, loan_id: str, doc_id: str) -> list[str]:
        name = f"loans/{loan_id}/documents/{doc_id}.pages.json"
        if not self.blobs.exists(name):
            raise KeyError(f"{doc_id} not found for {loan_id}")
        return [p["text"] for p in json.loads(self.blobs.read_text(name))["pages"]]
