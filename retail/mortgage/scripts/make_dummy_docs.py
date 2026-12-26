"""Builds dummy income documents (application, paystub, two W-2s) as text PDFs.

Everything is invented for Harrow Creek Bank (fictional). Run from the repo root:
    python scripts/make_dummy_docs.py
It also writes data/dummy_bank/sample.yaml (the review sample) and tests/bench/answer_key.yaml.
"""
from __future__ import annotations

import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

import openpyxl
import yaml
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
TAPE = ROOT / "data/dummy_bank/loan_tape/dummy_loan_tape_v1.xlsx"
DOCS = ROOT / "data/dummy_bank/documents"
BANK = "Harrow Creek Bank (fictional)"
SEED = 20261225

RED_FLAGS = ["LN-000052", "LN-000077"]          # planted on the tape: application income ~20% too high
EMPLOYERS = ["Northfield Logistics LLC", "Bramble & Cole Dental", "Silverpine Software Inc",
             "Quarry Lane Builders", "Otter Creek Health Partners", "Maple Ridge School District",
             "Copperleaf Insurance Agency", "Ironwood Manufacturing Co", "Bayline Freight Services",
             "Juniper Analytics Group"]
POSITIONS = ["Operations Manager", "Office Administrator", "Senior Developer", "Project Engineer",
             "Clinical Coordinator", "Teacher", "Account Executive", "Plant Supervisor",
             "Dispatcher", "Data Analyst"]
PERIODS = {"Weekly": 52, "Biweekly": 26, "Semi-monthly": 24, "Monthly": 12}


def money(x: float) -> str:
    return f"${x:,.2f}"


def load_tape() -> dict[str, dict]:
    wb = openpyxl.load_workbook(TAPE, read_only=True, data_only=True)
    ws = wb["Loan_Tape"]
    rows = ws.iter_rows(values_only=True)
    hdr = list(next(rows))
    return {r[0]: dict(zip(hdr, r)) for r in rows if r[0]}


def pick_sample(tape: dict[str, dict]) -> tuple[list[str], list[str]]:
    clean = [lid for lid, r in sorted(tape.items())
             if r["segment"] == "Residential Mortgage" and r["qc_red_flag"] != "Y"
             and r["scheduled_payment"]]
    return clean[:6], clean[6:8]   # 6 clean, 2 tricky


def page(c: canvas.Canvas, title: str, lines: list[str]):
    c.setFont("Helvetica-Bold", 13)
    c.drawString(54, 740, title)
    c.setFont("Helvetica", 10)
    c.drawString(54, 724, f"{BANK} - DUMMY DOCUMENT FOR TESTING, NOT A REAL RECORD")
    y = 696
    c.setFont("Helvetica", 11)
    for ln in lines:
        c.drawString(54, y, ln)
        y -= 18
    c.showPage()


def build_loan(lid: str, r: dict, kind: str, rng: random.Random) -> dict:
    note = r["note_date"].date() if hasattr(r["note_date"], "date") else r["note_date"]
    app_date = note - timedelta(days=55)
    pay_date = note - timedelta(days=rng.randint(10, 24))
    annual = round(r["scheduled_payment"] / 0.28 * 12 / 1000) * 1000   # salary consistent with a ~28% housing ratio
    i = int(lid[-3:]) % len(EMPLOYERS)
    employer, position = EMPLOYERS[i], POSITIONS[i]
    freq = {"biweekly": "Biweekly"}.get(kind, rng.choice(["Semi-monthly", "Monthly", "Semi-monthly"]))
    per_period = annual / PERIODS[freq]
    periods_ytd = max(1, int((pay_date - date(pay_date.year, 1, 1)).days / 365 * PERIODS[freq]))
    bonus = round(annual * 0.15, -2) if kind == "bonus" else 0.0
    w2 = {pay_date.year - 1: annual * 0.99 + bonus, pay_date.year - 2: annual * 0.97 + bonus}
    stated_monthly = annual / 12 * (1.2 if kind == "red_flag" else 1.0)

    d = DOCS / lid
    d.mkdir(parents=True, exist_ok=True)
    name = r["borrower_name"]

    c = canvas.Canvas(str(d / "application.pdf"), pagesize=LETTER)
    page(c, "Uniform Residential Loan Application (dummy form)", [
        "Section 1: Borrower information",
        f"Borrower name: {name}", f"Loan number: {lid}",
        f"Application date: {app_date.isoformat()}",
        f"Property: {r['property_address']}, {r['property_city']}, {r['property_state']}",
        f"Loan purpose: {r['loan_purpose']}", f"Occupancy: {r['occupancy']}"])
    page(c, "Section 2: Employment and income", [
        f"Employer: {employer}", f"Position: {position}",
        f"Start date: {(note - timedelta(days=365 * rng.randint(3, 9))).isoformat()}",
        f"Base monthly income: {money(stated_monthly)}",
        "Overtime monthly income: $0.00", "Bonus monthly income: $0.00",
        f"Total monthly income: {money(stated_monthly)}"])
    page(c, "Section 3: Declarations and signatures", [
        "The borrower declares the information above is true (dummy form).",
        "Borrower signature: [dummy, not signed]", f"Date: {app_date.isoformat()}"])
    c.save()

    c = canvas.Canvas(str(d / "paystub.pdf"), pagesize=LETTER)
    page(c, f"Earnings statement - {employer}", [
        f"Employee: {name}", f"Pay date: {pay_date.isoformat()}", f"Pay frequency: {freq}",
        f"Base pay (current period): {money(per_period)}",
        f"Gross pay (current period): {money(per_period)}",
        f"Gross pay (year to date): {money(per_period * periods_ytd)}"])
    c.save()

    docs = [{"doc_id": "application", "doc_type": "application", "file": "application.pdf", "pages": 3},
            {"doc_id": "paystub", "doc_type": "paystub", "file": "paystub.pdf", "pages": 1}]
    for yr, wages in sorted(w2.items(), reverse=True):
        f = f"w2_{yr}.pdf"
        c = canvas.Canvas(str(d / f), pagesize=LETTER)
        page(c, "Form W-2 Wage and Tax Statement (dummy)", [
            f"Tax year: {yr}", f"Employer: {employer}", f"Employee: {name}",
            f"Box 1 Wages, tips, other compensation: {wages:,.2f}"])
        c.save()
        docs.append({"doc_id": f"w2_{yr}", "doc_type": "w2", "file": f, "pages": 1, "tax_year": yr})
    (d / "index.json").write_text(json.dumps({"loan_id": lid, "documents": docs}, indent=2))

    expected = "fail" if kind == "red_flag" else "pass"
    return {"loan_id": lid, "kind": kind, "expected": expected,
            "required_citations": ({"all_of": [["application", 2]],
                                    "any_of": [["paystub", 1]] + [[f"w2_{y}", 1] for y in w2]}
                                   if expected == "fail" else None)}


def main():
    rng = random.Random(SEED)
    tape = load_tape()
    clean, tricky = pick_sample(tape)
    plan = [(l, "red_flag") for l in RED_FLAGS] + [(l, "clean") for l in clean] + \
           [(tricky[0], "biweekly"), (tricky[1], "bonus")]
    key = [build_loan(lid, tape[lid], kind, rng) for lid, kind in plan]

    (ROOT / "data/dummy_bank/sample.yaml").write_text(yaml.safe_dump(
        {"note": "Review sample for the income-check slice. Dummy loans only.",
         "loans": [k["loan_id"] for k in key]}, sort_keys=False))
    out_of_scope = [{"loan_id": lid, "red_flag_type": r["red_flag_type"], "status": "not in scope yet"}
                    for lid, r in sorted(tape.items()) if r["qc_red_flag"] == "Y" and lid not in RED_FLAGS]
    (ROOT / "tests/bench/answer_key.yaml").write_text(yaml.safe_dump(
        {"exam": "income_check", "gate": {"red_flags_caught": len(RED_FLAGS), "wrong_fails": 0},
         "loans": key, "later_agents": out_of_scope}, sort_keys=False))
    print(f"Built documents for {len(key)} loans in {DOCS.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.exit(main())
