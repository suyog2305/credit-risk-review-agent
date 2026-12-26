"""Phase 6: linesheet.xlsx content, demo helpers, and a headless smoke test of the Streamlit page."""

import json
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

from creditlens.demo import can_finalize, fact_rows, list_cases, run_paths, section5_rows
from creditlens.graph import ReviewRunner
from creditlens.models import LoanFacts
from tests.test_graph import SYNTH, _llm

ROOT = Path(__file__).resolve().parents[1]


def _final_case_01(tmp_path):
    runner = ReviewRunner(_llm("case_01"), checkpoint_path=tmp_path / "c.sqlite", runs_dir=tmp_path / "runs")
    runner.start("case_01", SYNTH / "case_01")
    runner.resume("case_01", {"reviewer": "A. Reviewer", "approve": True})
    return tmp_path / "runs" / "case_01"


def test_linesheet_has_every_sheet_and_cited_facts(tmp_path):
    folder = _final_case_01(tmp_path)
    book = load_workbook(BytesIO((folder / "linesheet.xlsx").read_bytes()))
    assert book.sheetnames == ["Summary", "Facts", "Ratios and tests", "Exceptions", "Gates",
                               "Narrative", "Judgement calls"]

    summary = {row[0].value: row[1].value for row in book["Summary"].iter_rows(min_row=2)}
    assert summary["Review status"] == "FINAL"
    assert summary["Tier"] == "GREEN"
    assert summary["Approved"] is True

    facts = {row[0].value: row for row in book["Facts"].iter_rows(min_row=2)}
    commitment = facts["commitment"]
    assert commitment[1].value == 18000
    assert commitment[2].value == "Loan Presentation"
    assert commitment[3].value == 1
    assert commitment[4].value  # verbatim quote present


def test_linesheet_has_no_formulas(tmp_path):
    folder = _final_case_01(tmp_path)
    book = load_workbook(BytesIO((folder / "linesheet.xlsx").read_bytes()))
    for ws in book.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                assert not (isinstance(cell.value, str) and cell.value.startswith("=")), cell.coordinate


def test_review_record_includes_facts_and_audit_has_export(tmp_path):
    folder = _final_case_01(tmp_path)
    record = json.loads((folder / "review.json").read_text(encoding="utf-8"))
    assert record["facts"]["commitment"]["citation"]["doc"] == "Loan Presentation"
    audit = json.loads((folder / "audit.json").read_text(encoding="utf-8"))
    assert audit[-1]["node"] == "export"


def test_fact_rows_keep_missing_reason_and_no_guess():
    assert fact_rows(None) == []

    rows = fact_rows(LoanFacts(**_blank_facts()))
    blank = next(r for r in rows if r["field"] == "commitment")
    assert blank["value"] == "" and blank["document"] == "" and blank["missing_reason"] == "Not stated"


def _blank_facts():
    from creditlens.models import ExtractedField
    missing = {"reason_if_missing": "Not stated"}
    return {name: ExtractedField(**missing) for name in LoanFacts.model_fields}


def test_section5_rows_skip_tests_not_run():
    rows = section5_rows([
        {"test": "Debt yield", "actual": 0.14, "limit": None, "result": "MONITOR", "exception_id": None},
        {"test": "Post-distribution DSCR", "result": ""},
    ])
    assert [r["test"] for r in rows] == ["Debt yield"]


def test_can_finalize_needs_approval_and_no_open_gates():
    assert can_finalize(0, True)
    assert not can_finalize(0, False)
    assert not can_finalize(1, True)


def test_case_list_and_run_paths():
    assert list_cases() == ["case_01", "case_02", "case_03", "case_03b", "case_04"]
    paths = run_paths("case_01", Path("runs"))
    assert paths["linesheet.xlsx"] == Path("runs") / "case_01" / "linesheet.xlsx"


def test_streamlit_page_starts_without_a_key():
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30).run()
    assert not at.exception
    assert any("Pick a case" in info.value for info in at.info)


def test_run_without_a_key_shows_the_missing_key_message(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=30).run()
    run_button = next(b for b in at.sidebar.button if b.label == "Run review")
    at = run_button.click().run()
    assert not at.exception
    assert any("ANTHROPIC_API_KEY is not set" in e.value for e in at.error)
