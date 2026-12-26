"""Build synthetic loan-document PDFs and ground truth (case.json) for each golden case.

Usage:  python scripts/make_synthetic_docs.py [output_dir]

Every figure is written as a text line such as "Commitment: 18,000". The matching
ground truth records the page and the exact line, so the citation verifier can check
it later. All borrowers and values are fictional and come from docs/test-cases.md.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from creditlens.docs.doc_names import DOC_FILES

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "data" / "synthetic"

DOCS = list(DOC_FILES)
FILES = DOC_FILES

# Ground-truth values from docs/test-cases.md. Amounts are $000.
BASE_CASE_01 = dict(
    commitment=18000, outstanding=17400, total_liens=18000, appraised_value=28000, nrv=21000,
    gross_revenue=9800, vacancy=0, opex=7200, monthly_pi=154.1667, term_yrs=10, amort_yrs=25,
    guarantor_liquidity=9000, bank_grade="4-Acceptable", nonaccrual=False,
    declining_or_stale_or_elevated=False,
)

CASES = [
    dict(
        case_id="case_01", borrower="Lakeview Suites LLC", property_label="Hotel",
        selectors=dict(property_type="hotel", recourse="recourse", collateral_type="improved_property"),
        recourse_text="Recourse (full guaranty)", stage="stabilized", stage_text="Stabilized",
        guaranty_text="Full guaranty by principals", guarantor_text="Principal guarantor",
        valuation_basis="As is", omit=[], extra={}, stage_inputs={},
        facts=BASE_CASE_01, reviewer_grade="4-Acceptable",
    ),
    dict(
        case_id="case_02", borrower="Harbor Point Retail LP", property_label="Retail - anchored",
        selectors=dict(property_type="retail_anchored", recourse="non_recourse", collateral_type="improved_property"),
        recourse_text="Non-recourse (limited guaranty)", stage="stabilized", stage_text="Stabilized",
        guaranty_text="Limited guaranty", guarantor_text="Limited guarantor",
        valuation_basis="As is", omit=[], extra=dict(guaranty_cap=12000), stage_inputs={},
        facts=dict(
            commitment=30000, outstanding=30000, total_liens=30000, appraised_value=45000, nrv=43200,
            gross_revenue=4100, vacancy=300, opex=1500, monthly_pi=208.3333, term_yrs=7, amort_yrs=30,
            guarantor_liquidity=18000, bank_grade="4-Acceptable", recovery_improbable=False,
            support_demonstrated=True,
        ),
        reviewer_grade="6-Special Mention",
    ),
    dict(
        case_id="case_03", borrower="Maple Ridge Apartments LLC", property_label="Multifamily",
        selectors=dict(property_type="multifamily", recourse="recourse", collateral_type="improved_property"),
        recourse_text="Recourse", stage="lease_up", stage_text="Lease-up",
        guaranty_text="Full guaranty", guarantor_text="Principal guarantor",
        valuation_basis="As stabilized", omit=[], extra={}, stage_inputs=dict(on_plan=True, reserve_months=14),
        facts=dict(
            commitment=20000, outstanding=19000, total_liens=20000, appraised_value=27000, nrv=20500,
            gross_revenue=2300, vacancy=520, opex=800, monthly_pi=116.6667, term_yrs=5, amort_yrs=30,
            guarantor_liquidity=6000, bank_grade="6-Special Mention", nonaccrual=False,
            declining_or_stale_or_elevated=False, stabilized_dscr=1.25, on_plan=True,
            interest_reserve_months=14,
        ),
        reviewer_grade="4W-Acceptable/Weak",
    ),
    dict(
        # Negative variant: 6-month reserve (carried = No). Recovery flag set to No (see golden fixtures).
        case_id="case_03b", borrower="Maple Ridge Apartments LLC", property_label="Multifamily",
        selectors=dict(property_type="multifamily", recourse="recourse", collateral_type="improved_property"),
        recourse_text="Recourse", stage="lease_up", stage_text="Lease-up",
        guaranty_text="Full guaranty", guarantor_text="Principal guarantor",
        valuation_basis="As stabilized", omit=[], extra={}, stage_inputs=dict(on_plan=True, reserve_months=6),
        facts=dict(
            commitment=20000, outstanding=19000, total_liens=20000, appraised_value=27000, nrv=20500,
            gross_revenue=2300, vacancy=520, opex=800, monthly_pi=116.6667, term_yrs=5, amort_yrs=30,
            guarantor_liquidity=6000, bank_grade="6-Special Mention", nonaccrual=False,
            declining_or_stale_or_elevated=False, stabilized_dscr=1.25, on_plan=True,
            interest_reserve_months=6, recovery_improbable=False,
        ),
        reviewer_grade="7-Substandard",
    ),
    dict(
        case_id="case_04", borrower="Cedar Court Offices LLC", property_label="Office",
        selectors=dict(property_type="office", recourse="recourse", collateral_type="improved_property"),
        recourse_text="Recourse", stage="stabilized", stage_text="Stabilized",
        guaranty_text="Full guaranty", guarantor_text="Principal guarantor",
        valuation_basis="As is", omit=["Operating Statement (T-12)"], extra={}, stage_inputs={},
        facts=dict(commitment=12000, appraised_value=16000, monthly_pi=75, bank_grade="4-Acceptable"),
        reviewer_grade=None,
    ),
]

# Where each ground-truth fact is printed. Each fact is printed exactly once.
FACT_DOC = {
    "commitment": "Loan Presentation", "outstanding": "Loan Presentation",
    "bank_grade": "Loan Presentation", "nonaccrual": "Loan Presentation",
    "declining_or_stale_or_elevated": "Loan Presentation", "on_plan": "Loan Presentation",
    "interest_reserve_months": "Loan Presentation", "recovery_improbable": "Loan Presentation",
    "support_demonstrated": "Loan Presentation",
    "monthly_pi": "Promissory Note", "term_yrs": "Promissory Note", "amort_yrs": "Promissory Note",
    "gross_revenue": "Operating Statement (T-12)", "vacancy": "Operating Statement (T-12)",
    "opex": "Operating Statement (T-12)",
    "appraised_value": "Appraisal Excerpt", "stabilized_dscr": "Appraisal Excerpt",
    "total_liens": "LTV Calc Form", "nrv": "LTV Calc Form",
    "guarantor_liquidity": "Guarantor Statement",
}

FACT_LABEL = {
    "commitment": "Commitment", "outstanding": "Outstanding", "bank_grade": "Bank grade",
    "nonaccrual": "Nonaccrual", "declining_or_stale_or_elevated": "Declining trend, stale appraisal or elevated risk",
    "on_plan": "On plan", "interest_reserve_months": "Interest reserve funded (months)",
    "recovery_improbable": "Recovery in full improbable", "support_demonstrated": "Support demonstrated",
    "monthly_pi": "Monthly principal and interest", "term_yrs": "Term (years)",
    "amort_yrs": "Amortization (years)", "gross_revenue": "Gross revenue", "vacancy": "Vacancy",
    "opex": "Operating expenses", "appraised_value": "Appraised value",
    "stabilized_dscr": "Stabilized DSCR (pro forma)", "total_liens": "Total liens incl. senior",
    "nrv": "Net realizable value (NRV)", "guarantor_liquidity": "Verified liquidity",
}


def fmt(value) -> str:
    """Print a value the way a document would: Yes/No for flags, thousands separators for whole amounts."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float)):
        return f"{int(value):,}" if float(value).is_integer() else f"{value:,}"
    return str(value)


def _fact(key: str, facts: dict) -> tuple[str, str] | None:
    """Line text and key for a fact, if this case states it."""
    if key not in facts:
        return None
    return f"{FACT_LABEL[key]}: {fmt(facts[key])}", key


def build_document_lines(case: dict) -> dict[str, list[tuple[str, str | None]]]:
    """Return doc name -> [(line, fact_key or None)]. Facts are placed where FACT_DOC says."""
    f, c = case["facts"], case
    lines: dict[str, list[tuple[str, str | None]]] = {d: [] for d in DOCS}

    def add(doc, line, key=None):
        lines[doc].append((line, key))

    def add_fact(key):
        if key in f:
            add(FACT_DOC[key], *_fact(key, f))

    # Loan Presentation
    add("Loan Presentation", f"Borrower: {c['borrower']}")
    add("Loan Presentation", f"Property type: {c['property_label']}")
    add("Loan Presentation", "Collateral type: Improved property")
    add("Loan Presentation", f"Recourse: {c['recourse_text']}")
    add("Loan Presentation", f"Stage: {c['stage_text']}")
    for key in ("commitment", "outstanding", "bank_grade", "nonaccrual",
                "declining_or_stale_or_elevated", "on_plan", "interest_reserve_months",
                "recovery_improbable", "support_demonstrated"):
        add_fact(key)

    # Promissory Note (principal is printed as text; the commitment fact sits in the Loan Presentation)
    if "commitment" in f:
        add("Promissory Note", f"Principal amount: {fmt(f['commitment'])}")
    for key in ("monthly_pi", "term_yrs", "amort_yrs"):
        add_fact(key)
    add("Promissory Note", f"Guaranty: {c['guaranty_text']}")

    # Operating Statement (T-12)
    if "gross_revenue" in f:
        for key in ("gross_revenue", "vacancy", "opex"):
            add_fact(key)
        noi = f["gross_revenue"] - f["vacancy"] - f["opex"]
        add("Operating Statement (T-12)", f"Net operating income: {fmt(noi)}")

    # Rent Roll (summary) carries no figures, so it cannot conflict with the fact set
    add("Rent Roll (summary)", "Summary: See unit schedule attached")

    # Appraisal Excerpt
    add("Appraisal Excerpt", f"Valuation basis: {c['valuation_basis']}")
    for key in ("appraised_value", "stabilized_dscr"):
        add_fact(key)

    # LTV Calc Form
    if "commitment" in f:
        add("LTV Calc Form", f"Commitment: {fmt(f['commitment'])}")
    for key in ("total_liens", "nrv"):
        add_fact(key)
    if "appraised_value" in f:
        add("LTV Calc Form", f"Appraised value: {fmt(f['appraised_value'])}")

    # Guarantor Statement
    add("Guarantor Statement", f"Guarantor: {c['guarantor_text']}")
    add_fact("guarantor_liquidity")
    if "guaranty_cap" in c["extra"]:
        add("Guarantor Statement", f"Guaranty cap: {fmt(c['extra']['guaranty_cap'])}")

    # Title Summary
    if "total_liens" in f:
        add("Title Summary", f"Total liens of record incl. senior: {fmt(f['total_liens'])}")
    else:
        add("Title Summary", "Lien schedule: Not provided")

    return lines


def check_every_fact_placed(case: dict) -> None:
    placed = {key for doc_lines in build_document_lines(case).values() for _, key in doc_lines if key}
    expected = set(case["facts"]) & set(FACT_DOC)
    missing = expected - placed
    if missing:
        raise ValueError(f"{case['case_id']}: facts never printed: {sorted(missing)}")


def render_pdf(path: Path, title: str, lines: list[str]) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setTitle(title)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(72, 740, title)
    c.setFont("Helvetica", 9)
    c.drawString(72, 724, "Synthetic document. Fictional Example Bank data only.")
    c.setFont("Helvetica", 11)
    y = 690
    for line in lines:
        c.drawString(72, y, line)
        y -= 18
    c.save()


def build_case(case: dict, out_dir: Path) -> dict:
    """Write one case's PDFs and case.json. Returns the ground-truth dict."""
    check_every_fact_placed(case)
    case_dir = out_dir / case["case_id"]
    case_dir.mkdir(parents=True, exist_ok=True)

    lines_by_doc = build_document_lines(case)
    ground_truth: dict[str, dict] = {}
    documents: dict[str, dict] = {}
    for doc in DOCS:
        if doc in case["omit"]:
            documents[doc] = {"file": None, "status": "not provided"}
            continue
        rendered = []
        for line, key in lines_by_doc[doc]:
            rendered.append(line)
            if key:
                ground_truth[key] = {"value": case["facts"][key], "doc": doc, "page": 1, "quote": line}
        render_pdf(case_dir / FILES[doc], doc, rendered)
        documents[doc] = {"file": FILES[doc], "status": "provided"}

    record = {
        "case_id": case["case_id"],
        "borrower": case["borrower"],
        "selectors": case["selectors"],
        "stage": dict(stage=case["stage"], **case["stage_inputs"]),
        "reviewer_grade": case["reviewer_grade"],
        "documents": documents,
        "facts": ground_truth,
    }
    (case_dir / "case.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    return record


def build_all(out_dir: Path = DEFAULT_OUT) -> dict[str, dict]:
    return {case["case_id"]: build_case(case, out_dir) for case in CASES}


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    built = build_all(target)
    for cid, rec in built.items():
        print(f"{cid}: {len(rec['facts'])} facts, {sum(d['status'] == 'provided' for d in rec['documents'].values())} documents")
