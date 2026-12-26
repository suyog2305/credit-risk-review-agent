"""Excel line sheet built from the review record (architecture node 10).

Input is the JSON-shaped record that the export node writes to review.json, so the workbook
and the JSON always describe the same review. Every sheet is plain values: no formulas,
so a reader can open it anywhere and nothing recalculates differently from the engine.
"""

from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
HEADER_FONT = Font(bold=True, color="FFFFFF")
WRAP = Alignment(wrap_text=True, vertical="top")

RATIO_LABELS = [
    ("trailing_dscr", "Trailing DSCR"),
    ("governing_dscr", "Governing DSCR"),
    ("governing_basis", "Governing basis"),
    ("ltv", "LTV"),
    ("supervisory_ltv", "Supervisory LTV"),
    ("collateral_coverage", "Collateral coverage"),
    ("guarantor_liquidity_ratio", "Guarantor liquidity ratio"),
    ("debt_yield", "Debt yield"),
    ("noi", "NOI"),
    ("annual_debt_service", "Annual debt service"),
]

SECTIONS = ["overview", "financial_performance", "collateral_guaranty", "policy_exceptions",
            "rating_validation", "conclusion"]


def _header(ws, columns: list[str]) -> None:
    ws.append(columns)
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = WRAP
    ws.freeze_panes = "A2"


def _widths(ws, widths: list[int]) -> None:
    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(index)].width = width


def _value(v):
    return "" if v is None else v


def _sheet_summary(wb: Workbook, record: dict) -> None:
    ws = wb.active
    ws.title = "Summary"
    results = record.get("results") or {}
    reviewer = record.get("reviewer") or {}
    rubric = results.get("rubric") or {}
    facts = record.get("facts") or {}
    bank_grade = (facts.get("bank_grade") or {}).get("value")
    rows = [
        ("Case", record.get("case_id")),
        ("Review status", record.get("status")),
        ("Tier", results.get("tier")),
        ("Bank grade", bank_grade),
        ("Grade in use", results.get("reviewer_grade")),
        ("Rating action", results.get("rating_action")),
        ("Rubric status", rubric.get("status")),
        ("Rubric baseline", rubric.get("baseline_label")),
        ("Rubric row", rubric.get("rule_number")),
        ("Override check", results.get("override_check")),
        ("Reviewer", reviewer.get("reviewer")),
        ("Approved", reviewer.get("approved")),
        ("Override reason code", reviewer.get("reason_code")),
        ("Open gates", results.get("open_gates")),
        ("Exceptions", results.get("exception_count")),
    ]
    _header(ws, ["Item", "Value"])
    for label, value in rows:
        ws.append([label, _value(value)])
    _widths(ws, [28, 40])


def _sheet_facts(wb: Workbook, record: dict) -> None:
    ws = wb.create_sheet("Facts")
    _header(ws, ["Field", "Value", "Document", "Page", "Verbatim quote", "Reason if missing"])
    for name, field in (record.get("facts") or {}).items():
        citation = field.get("citation") or {}
        ws.append([name, _value(field.get("value")), _value(citation.get("doc")),
                   _value(citation.get("page")), _value(citation.get("quote")),
                   _value(field.get("reason_if_missing"))])
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = WRAP
    _widths(ws, [28, 16, 24, 8, 70, 24])


def _sheet_ratios_tests(wb: Workbook, record: dict) -> None:
    ws = wb.create_sheet("Ratios and tests")
    ratios = (record.get("results") or {}).get("ratios") or {}
    _header(ws, ["Ratio", "Value"])
    for key, label in RATIO_LABELS:
        ws.append([label, _value(ratios.get(key))])
    ws.append([])
    ws.append(["Section 5 test", "Actual", "Limit", "Result", "Exception", "Severity", "Note"])
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)
    for test in (record.get("results") or {}).get("tests") or []:
        ws.append([test.get("test"), _value(test.get("actual")), _value(test.get("limit")),
                   _value(test.get("result")), _value(test.get("exception_id")),
                   _value(test.get("severity")), _value(test.get("note"))])
    _widths(ws, [28, 14, 14, 18, 12, 10, 60])


def _sheet_exceptions(wb: Workbook, record: dict) -> None:
    ws = wb.create_sheet("Exceptions")
    _header(ws, ["Exception", "Label", "Severity", "Detail"])
    for finding in (record.get("results") or {}).get("findings") or []:
        ws.append([finding.get("exception_id"), finding.get("label"),
                   _value(finding.get("severity")), finding.get("detail")])
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = WRAP
    _widths(ws, [12, 36, 10, 80])


def _sheet_gates(wb: Workbook, record: dict) -> None:
    ws = wb.create_sheet("Gates")
    _header(ws, ["Gate", "Name", "Status", "Message"])
    for gate in (record.get("results") or {}).get("gates") or []:
        ws.append([gate.get("id"), gate.get("name"), gate.get("status"), gate.get("message")])
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = WRAP
    _widths(ws, [12, 40, 10, 80])


def _sheet_narrative(wb: Workbook, record: dict) -> None:
    ws = wb.create_sheet("Narrative")
    _header(ws, ["Section", "Text"])
    narrative = record.get("narrative") or {}
    for section in SECTIONS:
        ws.append([section.replace("_", " ").title(), narrative.get(section, "")])
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = WRAP
    _widths(ws, [24, 100])


def _sheet_judgement_calls(wb: Workbook, record: dict) -> None:
    ws = wb.create_sheet("Judgement calls")
    _header(ws, ["Item", "Decision", "Rule", "Status"])
    for call in record.get("judgement_calls") or []:
        ws.append([call.get("item"), call.get("decision"), _value(call.get("rule")), call.get("status")])
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = WRAP
    _widths(ws, [28, 60, 16, 22])


def build_linesheet(record: dict) -> bytes:
    """Return the xlsx file as bytes. The caller decides where it is saved or served."""
    wb = Workbook()
    _sheet_summary(wb, record)
    _sheet_facts(wb, record)
    _sheet_ratios_tests(wb, record)
    _sheet_exceptions(wb, record)
    _sheet_gates(wb, record)
    _sheet_narrative(wb, record)
    _sheet_judgement_calls(wb, record)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
