"""The three read-only tools. Same code behind the MCP server and the in-process client.

Rules every tool follows:
- scoped: only loans in the review sample, only fields the agent is allowed to see
- logged: one audit line per call, written before the result goes back
"""
from __future__ import annotations

import time

from mqc.search.local_index import search as search_pages_text

from mqc.audit.logger import AuditLogger
from mqc.config import Settings


class ToolError(Exception):
    pass


class LoanToolService:
    def __init__(self, settings: Settings, source, audit: AuditLogger, agent: str = "income_check",
                 sample: set[str] | None = None):
        self.source = source
        self.audit = audit
        self.agent = agent
        self.allowed_fields = settings.agents[agent].allowed_fields
        self.allowed_tools = set(settings.agents[agent].allowed_tools)
        # the review sample: from the published sample file, or handed in by the QC engine for its cycle
        self.sample = set(sample) if sample is not None else set(source.sample_loans())

    def _call(self, tool: str, args: dict, fn, client_run_id: str | None = None):
        t0 = time.perf_counter()
        try:
            if tool not in self.allowed_tools:
                raise ToolError(f"tool '{tool}' is not allowed for agent '{self.agent}'")
            loan_id = args.get("loan_id")
            if loan_id not in self.sample:
                raise ToolError(f"loan {loan_id} is not in the review sample")
            result, logged = fn()
            self.audit.log("tool_call", tool=tool, agent=self.agent, args=args, ok=True, client_run_id=client_run_id,
                           returned=logged, ms=round((time.perf_counter() - t0) * 1000, 1))
            return result
        except Exception as e:
            self.audit.log("tool_call", tool=tool, agent=self.agent, args=args, ok=False, client_run_id=client_run_id,
                           error=str(e), ms=round((time.perf_counter() - t0) * 1000, 1))
            raise ToolError(str(e)) from None

    def get_loan(self, loan_id: str, client_run_id: str | None = None) -> dict:
        def fn():
            row = self.source.loan_row(loan_id)
            if row is None:
                raise ToolError(f"loan {loan_id} not on the tape")
            out = {k: row.get(k) for k in self.allowed_fields}
            return out, {"fields": sorted(out)}
        return self._call("get_loan", {"loan_id": loan_id}, fn, client_run_id)

    def list_documents(self, loan_id: str, client_run_id: str | None = None) -> list[dict]:
        def fn():
            docs = [{k: d[k] for k in ("doc_id", "doc_type", "pages", "tax_year") if k in d}
                    for d in self.source.document_index(loan_id)]
            return docs, {"doc_ids": [d["doc_id"] for d in docs]}
        return self._call("list_documents", {"loan_id": loan_id}, fn, client_run_id)

    def get_pages(self, loan_id: str, doc_id: str, pages: list[int] | None = None,
                  client_run_id: str | None = None) -> list[dict]:
        def fn():
            texts = self.source.page_texts(loan_id, doc_id)
            want = pages or list(range(1, len(texts) + 1))
            bad = [p for p in want if p < 1 or p > len(texts)]
            if bad:
                raise ToolError(f"{doc_id} has {len(texts)} pages; asked for {bad}")
            out = [{"doc_id": doc_id, "page": p, "text": texts[p - 1]} for p in want]
            return out, {"doc_id": doc_id, "pages": want}
        return self._call("get_pages", {"loan_id": loan_id, "doc_id": doc_id, "pages": pages}, fn, client_run_id)

    def search_pages(self, loan_id: str, query: str, top: int = 3, client_run_id: str | None = None) -> list[dict]:
        def fn():
            pages = [{"doc_id": d["doc_id"], "page": i, "text": t}
                     for d in self.source.document_index(loan_id)
                     for i, t in enumerate(self.source.page_texts(loan_id, d["doc_id"]), start=1)]
            hits = search_pages_text(pages, query, top)
            return hits, {"hits": [(h["doc_id"], h["page"]) for h in hits]}
        return self._call("search_pages", {"loan_id": loan_id, "query": query, "top": top}, fn, client_run_id)
