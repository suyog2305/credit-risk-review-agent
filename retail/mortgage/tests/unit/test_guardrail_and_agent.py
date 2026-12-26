import asyncio

from mqc.guardrails.citations import check
from mqc.llm.mock import MockModel
from mqc.runner import review

PAGES = {("application", 2): "Base monthly income: $8,000.00\nTotal monthly income: $8,000.00"}


def test_real_quote_passes():
    assert check({"doc_id": "application", "page": 2, "quote": "Total monthly income: $8,000.00"}, PAGES)[0]


def test_made_up_quote_is_thrown_out():
    ok, why = check({"doc_id": "application", "page": 2, "quote": "Total monthly income: $9,999.00"}, PAGES)
    assert not ok and "not found" in why


def test_page_that_was_never_read_is_thrown_out():
    ok, why = check({"doc_id": "application", "page": 7, "quote": "Total monthly income: $8,000.00"}, PAGES)
    assert not ok and "does not exist" in why


def test_agent_drops_value_with_fake_quote_and_logs_it(settings_file, audit_lines):
    findings, _, _ = asyncio.run(review(["LN-000001"], settings_file, "in_process",
                                        mock=MockModel(inject_bad_citation=True)))
    assert findings[0]["result"] == "needs_review"      # stated income was dropped, so no guess is made
    assert any(l["event"] == "citation_rejected" for l in audit_lines())


def test_agent_catches_red_flag_with_page_citations(settings_file):
    findings, usage, _ = asyncio.run(review(["LN-000052", "LN-000001"], settings_file, "in_process"))
    red, clean = findings
    assert red["result"] == "fail" and clean["result"] == "pass"
    assert ("application", 2) in {(c["doc_id"], c["page"]) for c in red["citations"]}
    assert usage["LN-000052"]["calls"] == 1 and usage["LN-000052"]["input_tokens"] > 0
