import asyncio

import pytest

from mqc.audit.logger import AuditLogger
from mqc.sources.local_folder import make_source
from mqc.tools.client import McpToolClient
from mqc.tools.service import LoanToolService, ToolError


@pytest.fixture
def svc(settings):
    return LoanToolService(settings, make_source(settings), AuditLogger(settings.path(settings.audit.path)))


def test_get_loan_returns_only_allowed_fields(svc, settings):
    row = svc.get_loan("LN-000052")
    assert set(row) == set(settings.agents["income_check"].allowed_fields)
    assert "borrower_name" not in row


def test_get_pages_labels_page_numbers(svc):
    pages = svc.get_pages("LN-000052", "application", [2])
    assert pages[0]["page"] == 2 and "Total monthly income" in pages[0]["text"]


def test_refuses_loan_outside_sample_and_logs_it(svc, audit_lines):
    with pytest.raises(ToolError, match="not in the review sample"):
        svc.list_documents("LN-000004")
    last = audit_lines()[-1]
    assert last["event"] == "tool_call" and last["ok"] is False


def test_refuses_page_that_does_not_exist(svc):
    with pytest.raises(ToolError, match="has 1 pages"):
        svc.get_pages("LN-000052", "paystub", [3])


def test_every_call_is_logged(svc, audit_lines):
    svc.list_documents("LN-000052")
    assert audit_lines()[-1]["returned"]["doc_ids"][0] == "application"


def test_mcp_round_trip(settings_file):
    async def go():
        async with McpToolClient("test-run", settings_path=settings_file) as c:
            return await c.get_loan("LN-000052"), await c.list_documents("LN-000052")
    loan, docs = asyncio.run(go())
    assert loan["loan_id"] == "LN-000052" and "borrower_name" not in loan
    assert {"application", "paystub", "w2"} <= {d["doc_type"] for d in docs}
