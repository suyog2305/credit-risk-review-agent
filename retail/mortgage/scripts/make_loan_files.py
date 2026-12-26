"""Builds the dummy loan files (both waves) for the QC engine as text PDFs.

Every value comes from the dummy tape, so files agree with the tape except where data/dummy_bank/plants.yaml
plants a problem on purpose. Each line is "Label: value", the way a reader (model or person) quotes it.
Everything is invented for Harrow Creek Bank (fictional). Run from the repo root:
    python scripts/make_loan_files.py          # every loan on the tape (121)
    python scripts/make_loan_files.py --sample # only the sampled and planted loans
Existing income documents (application, paystub, W-2s) are kept; missing ones are created.
"""
from __future__ import annotations

import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

import yaml
from pypdf import PdfReader
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]

from make_dummy_docs import build_loan, page  # noqa: E402

from mqc.config import load_settings  # noqa: E402
from mqc.engine.conditions import add_months  # noqa: E402
from mqc.engine.service import QCEngine  # noqa: E402

DOCS = ROOT / "data/dummy_bank/documents"
BANK = "Harrow Creek Bank (fictional)"
REVIEW_DATE = date(2026, 11, 30)
SEED = 20261226


def money(x) -> str:
    return f"${float(x):,.2f}"


def bdays_before(d: date, n: int) -> date:
    while n > 0:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def bdays_after(d: date, n: int) -> date:
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def d(v) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def stated_income(loan_dir: Path) -> float | None:
    p = loan_dir / "application.pdf"
    if not p.exists():
        return None
    for t in (pg.extract_text() or "" for pg in PdfReader(str(p)).pages):
        for line in t.splitlines():
            if line.startswith("Total monthly income:"):
                return float(line.split(":", 1)[1].replace("$", "").replace(",", ""))
    return None


def paystub_run_rate(loan_dir: Path) -> float | None:
    p = loan_dir / "paystub.pdf"
    if not p.exists():
        return None
    text = "\n".join(pg.extract_text() or "" for pg in PdfReader(str(p)).pages)
    vals = dict(line.split(": ", 1) for line in text.splitlines() if ": " in line)
    per = {"Weekly": 52, "Biweekly": 26, "Semi-monthly": 24, "Monthly": 12}[vals["Pay frequency"].strip()]
    return float(vals["Base pay (current period)"].replace("$", "").replace(",", "")) * per / 12


def residential_docs(r: dict, lid: str, rng, income: float, supported: float) -> dict[str, tuple[str, list[str]]]:
    note = d(r["note_date"])
    app = note - timedelta(days=40)
    amount = float(r["original_amount"])
    rate = float(r["current_rate"]) * 100
    value = float(r["original_appraised_value"])
    debts = round(supported * 0.12, 2)
    housing = float(r["scheduled_payment"])
    dti = round((housing + debts) / supported * 100, 2) if supported else 0
    ltv = round(amount / value * 100, 2)
    legal = f"LD-{lid[-6:]}-{r['property_zip']}"
    arm = r["rate_type"] == "ARM"
    zone = str(r["flood_zone"] or "X")
    high_flood = zone.upper().startswith(("A", "V"))
    le = bdays_after(app, 2)
    cd_received = bdays_before(note, 4)
    cd_issue = cd_received - timedelta(days=1)
    appraisal_date = note - timedelta(days=50)
    credit_date = note - timedelta(days=25)
    voe = bdays_before(note, 4)
    stmt_end = note - timedelta(days=20)
    cash_to_close = round(amount * 0.03 + (value - amount if r["loan_purpose"] == "Purchase" else 0), 2)
    reserves_req = 2 if amount < 1_000_000 else 6
    assets = round(cash_to_close + housing * (reserves_req + 3), 2)
    hist = r.get("payment_history_12m") or ""
    dpd = int(r.get("dpd") or 0)
    delinquent = dpd >= 30
    start = d(r["delinquency_start_date"]) if r.get("delinquency_start_date") else None
    contact_day, notice_day = 20 + rng.randint(0, 10), 30 + rng.randint(0, 10)
    return {
        "underwriting_summary": ("Uniform Underwriting and Transmittal Summary (1008, dummy)", [
            f"Loan number: {lid}", f"Loan amount: {money(amount)}", f"Note rate: {rate:.3f}%",
            f"Loan term (months): {r['original_term_months']}",
            f"Qualifying monthly income: {money(income)}", f"Total monthly debt: {money(housing + debts)}",
            f"DTI ratio: {round((housing + debts) / income * 100, 2):.2f}%", f"LTV ratio: {ltv:.2f}%",
            f"CLTV ratio: {ltv:.2f}%", f"Appraised value: {money(value)}", f"Occupancy: {r['occupancy']}",
            f"Property type: {r['property_type']}", "Loan labelled QM: Yes", "Points and fees: 1.20%",
            "ATR factors considered (of 8): 8"]),
        "aus_findings": ("Automated underwriting findings (dummy)", [
            "AUS recommendation: Approve/Eligible", f"Loan amount: {money(amount)}", f"Note rate: {rate:.3f}%",
            f"Monthly income: {money(income)}", f"DTI ratio: {round((housing + debts) / income * 100, 2):.2f}%",
            f"Appraised value: {money(value)}", f"Reserves required (months): {reserves_req}",
            "Condition 1: Verify employment - Cleared (verbal VOE in file)",
            "Condition 2: Verify assets - Cleared (statements in file)", "Open conditions: 0",
            "Income documentation required: 30 days paystubs and 2 years W-2"]),
        "voe": ("Verbal verification of employment (dummy)", [
            f"Borrower: {r['borrower_name']}", f"Verification date: {voe.isoformat()}",
            "Employment status: Active", "Verified by: QC dummy caller"]),
        "tax_transcript": ("IRS wage and income transcript (dummy, Form 4506-C)", [
            "Transcripts match returns used: Yes", "Self-employed: No",
            "Cash-flow analysis in file: Not required"]),
        "credit_report": ("Tri-merge credit report (dummy)", [
            f"Report date: {credit_date.isoformat()}", f"Representative score: {r['fico_original']}",
            "Other real estate owned (properties): 0", "Mortgage tradelines: 1",
            f"Monthly debt payments: {money(debts)}", "Debts counted in DTI or exclusion documented: Yes",
            "Inquiries last 90 days: 1", "Inquiries explained: Yes"]),
        "appraisal": ("Uniform Residential Appraisal Report (dummy)", [
            f"Effective date: {appraisal_date.isoformat()}", f"Appraised value: {money(value)}",
            f"Purchase price: {money(value if r['loan_purpose'] == 'Purchase' else 0)}",
            f"Property type: {r['property_type']}", f"Occupancy: {r['occupancy']}",
            "Comparable sales used: 3", "Value supported by comparables: Yes",
            "Adverse conditions: None noted", "Subject-to repairs: None", "Form 1004D date: None"]),
        "note": ("Promissory note (dummy)", [
            f"Borrower: {r['borrower_name']}", f"Note date: {note.isoformat()}",
            f"Principal amount: {money(amount)}", f"Interest rate: {rate:.3f}%",
            f"Term (months): {r['original_term_months']}", "Borrower signature: Signed",
            f"Riders listed: {'ARM rider' if arm else 'None'}", "Riders attached and signed: Yes"]),
        "mortgage": ("Mortgage / deed of trust (dummy)", [
            f"Borrower: {r['borrower_name']}", "Signed by all borrowers: Yes", "Notarized: Yes",
            "Recorded: Yes", f"Recording date: {(note + timedelta(days=12)).isoformat()}",
            f"Legal description ID: {legal}"]),
        "title_policy": ("Lender's title policy (dummy)", [
            "Lien position: First", f"Legal description ID: {legal}", "Unacceptable exceptions: None"]),
        "flood_determination": ("FEMA standard flood hazard determination (dummy)", [
            f"Flood zone: {zone}", f"Determination date: {(note - timedelta(days=30)).isoformat()}",
            f"Flood insurance required: {'Yes' if high_flood else 'No'}",
            f"Flood notice date: {(note - timedelta(days=10)).isoformat() if high_flood else 'None'}",
            f"Flood policy coverage: {money(min(amount, 250000)) if r['flood_insurance_flag'] == 'Y' else '$0.00'}",
            f"Required flood coverage: {money(min(amount, 250000, value * 0.8)) if high_flood else '$0.00'}"]),
        "hazard_policy": ("Homeowners insurance declarations (dummy)", [
            f"Policy period start: {(REVIEW_DATE - timedelta(days=120)).isoformat()}",
            f"Policy period end: {(REVIEW_DATE + timedelta(days=245)).isoformat()}",
            f"Dwelling coverage: {money(max(amount, value * 0.8))}", f"Loan amount: {money(amount)}",
            f"Mortgagee clause: {BANK} ISAOA", "Deductible: $2,500.00", "Maximum deductible allowed: $5,000.00"]),
        "le_cd": ("Loan Estimate and Closing Disclosure record (dummy)", [
            f"Application date: {app.isoformat()}", f"LE issue date: {le.isoformat()}",
            f"CD issue date: {cd_issue.isoformat()}", f"CD received date: {cd_received.isoformat()}",
            f"Closing date: {note.isoformat()}", "Corrected CD needed: No",
            "Fee tolerance result: Within tolerance", "Changed circumstance: None",
            "Tolerance cure amount: $0.00"]),
        "assets": ("Asset verification (dummy bank statements)", [
            f"Statement period end: {stmt_end.isoformat()}", "Days covered by statements: 60",
            f"Verified assets: {money(assets)}", f"Cash to close: {money(cash_to_close)}",
            f"Reserves required: {money(housing * reserves_req)}",
            "Large deposits sourced: Yes", "Gift funds: None"]),
        "dti_worksheet": ("QC DTI recalculation (dummy)", [
            f"Recalculated monthly income: {money(supported)}", f"Recalculated monthly debts: {money(housing + debts)}",
            f"Recalculated DTI: {dti:.2f}%", f"AUS DTI: {round((housing + debts) / income * 100, 2):.2f}%"]),
        "payment_history": ("Payment history (dummy servicing extract)", [
            f"As of date: {REVIEW_DATE.isoformat()}", f"Days past due: {dpd}",
            f"12-month history (oldest first): {hist}", f"Credit reported status: {r.get('credit_reported_status')}"]),
        "rating_rationale": ("Risk rating rationale (dummy)", [
            f"Rating: {r['risk_rating_name']}", f"Rationale date: {r['risk_rating_date']}",
            f"Refreshed FICO cited: {r['fico_refresh']}", f"Current LTV cited: {float(r['current_ltv']) * 100:.1f}%",
            "Uses current facts: Yes"]),
        "loss_mitigation": ("Collections and loss mitigation record (dummy)", [
            f"Delinquent: {'Yes' if delinquent else 'No'}",
            f"Live contact day: {contact_day if delinquent else 'None'}",
            f"Early intervention notice day: {notice_day if delinquent else 'None'}",
            "Loss mitigation application received: No", "Foreclosure referral while application pending: No",
            f"Delinquency start: {start.isoformat() if start else 'None'}"]),
        "hmda_record": ("HMDA loan application register entry (dummy)", [
            "Action taken: Loan originated", f"Loan amount: {money(amount)}",
            f"Property state: {r['property_state']}", f"Occupancy: {r['occupancy']}"]),
    }


def home_equity_docs(r, lid, rng, income, supported):
    note = d(r["note_date"])
    heloc = r["heloc_flag"] == "Y"
    line = float(r["credit_limit"] or r["original_amount"])
    senior = float(r["senior_lien_balance"] or 0)
    value = float(r["original_appraised_value"])
    sign = note
    disb = bdays_after(sign, 4)
    zone = str(r["flood_zone"] or "X")
    status = r.get("line_status") or ("Closed-end" if not heloc else "Open")
    docs = {
        ("credit_agreement" if heloc else "note"): ("Home equity line agreement (dummy)" if heloc else "Home equity note (dummy)", [
            f"Borrower: {r['borrower_name']}", f"Agreement date: {note.isoformat()}",
            f"{'Credit limit' if heloc else 'Principal amount'}: {money(line)}",
            "Signed by all borrowers and required owners: Yes",
            f"Rate index: {'Prime rate (published)' if heloc else 'Fixed'}", f"Margin: {'1.00%' if heloc else 'None'}",
            f"Draw period end: {r.get('draw_end_date') or 'None'}"]),
        "mortgage": ("Home equity mortgage (dummy)", ["Signed by all borrowers: Yes", "Notarized: Yes", "Recorded: Yes"]),
        "lien_search": ("Lien search (dummy)", [f"Lien position confirmed: {r['lien_position']}",
                                                 f"Senior lien balance verified: {money(senior)}"]),
        "valuation": ("Property valuation (dummy)", [
            f"Valuation type: {'Full appraisal' if line > 250000 else 'AVM'}",
            f"Valuation date: {(note - timedelta(days=30)).isoformat()}", f"Value: {money(value)}",
            f"Valuation type required: {'Full appraisal' if line > 250000 else 'AVM'}"]),
        "flood_determination": ("FEMA standard flood hazard determination (dummy)", [
            f"Flood zone: {zone}", f"Flood policy coverage: {money(line + senior) if r['flood_insurance_flag'] == 'Y' else '$0.00'}"]),
        "hazard_policy": ("Homeowners insurance declarations (dummy)", [
            f"Policy period end: {(REVIEW_DATE + timedelta(days=200)).isoformat()}",
            f"Mortgagee clause: {BANK} ISAOA"]),
        "rescission_notice": ("Notice of right to cancel (dummy)", [
            "Delivered to every owner with a right to cancel: Yes", f"Signing date: {sign.isoformat()}",
            f"First disbursement date: {disb.isoformat()}"]),
        "credit_report": ("Credit report (dummy)", [f"Representative score: {r['fico_original']}",
                                                   f"Monthly debt payments: {money(supported * 0.10)}"]),
        "voe": ("Verbal verification of employment (dummy)", ["Employment status: Active",
                                                              "Income verified to policy level: Yes"]),
        "dti_worksheet": ("QC DTI recalculation (dummy)", [
            f"Recalculated DTI: {round(min(42.0, 25 + rng.random() * 10), 2):.2f}%"]),
        "underwriting_worksheet": ("Home equity underwriting worksheet (dummy)", ["ATR factors considered (of 8): 8"]),
        "payment_history": ("Payment history (dummy servicing extract)", [
            f"Days past due: {r.get('dpd') or 0}", f"12-month history (oldest first): {r.get('payment_history_12m')}"]),
        "rating_rationale": ("Risk rating rationale (dummy)", [
            f"Rating: {r['risk_rating_name']}", "Uses current facts: Yes", "Senior lien status reviewed: Yes"]),
        "loss_mitigation": ("Collections and loss mitigation record (dummy)", [
            f"Live contact day: {20 + rng.randint(0, 10) if (r.get('dpd') or 0) >= 30 else 'None'}",
            f"Early intervention notice day: {30 + rng.randint(0, 10) if (r.get('dpd') or 0) >= 30 else 'None'}",
            "Loss mitigation application received: No", "Foreclosure referral while application pending: No"]),
    }
    if heloc:
        app = note - timedelta(days=30)
        docs["heloc_disclosures"] = ("HELOC disclosures (dummy)", [
            f"Application date: {app.isoformat()}", "Application channel: In person",
            f"Early disclosure date: {app.isoformat()}", f"Brochure date: {app.isoformat()}",
            "Early disclosure content complete: Yes",
            f"Account-opening disclosure date: {sign.isoformat()}",
            f"First draw date: {disb.isoformat()}", "Rate changes calculated correctly: Yes"])
        if status in ("Frozen", "Reduced"):
            action = d(r.get("delinquency_start_date") or REVIEW_DATE) + timedelta(days=40)
            docs["line_action_notice"] = ("Line freeze or reduction notice (dummy)", [
                f"Action: {status}", f"Action date: {action.isoformat()}",
                f"Notice date: {bdays_after(action, 2).isoformat()}",
                "Reason: Borrower default on material obligation", "Permitted reason documented: Yes"])
    else:
        app = note - timedelta(days=40)
        docs["le_cd"] = ("Loan Estimate and Closing Disclosure record (dummy)", [
            f"Application date: {app.isoformat()}", f"LE issue date: {bdays_after(app, 2).isoformat()}",
            f"CD received date: {bdays_before(note, 4).isoformat()}", f"Closing date: {note.isoformat()}",
            "Fee tolerance result: Within tolerance"])
    return docs


def gnma_docs(r, lid, rng):
    buyout = d(r["buyout_date"]) if r.get("buyout_date") else None
    upb = float(r["current_upb"])
    return {
        "insurance_certificate": ("Government insurance or guaranty record (dummy)", [
            f"Program: {r['gov_program']}", f"Case number: {r['gov_program']}-{lid[-6:]}",
            "Insurance in force: Yes", "Premiums current: Yes"]),
        "pool_record": ("Ginnie Mae pool record (dummy)", [
            f"Pool number: {r['pool_number']}", "Pool issue date: 2019-04-01",
            f"Removal date: {buyout.isoformat() if buyout else 'Pending'}",
            f"Removal reported in monthly pool report: {'Yes' if buyout else 'Pending'}",
            f"Principal passed to bondholders next month: {'Yes' if buyout else 'Pending'}"]),
        "buyout_record": ("Buyout record (dummy)", [
            f"Buyout date: {buyout.isoformat() if buyout else 'Pending'}",
            f"Buyout reason: {r['buyout_reason_code']}", f"Remaining principal balance: {money(upb)}",
            "Principal already advanced: $0.00", f"Buyout amount: {money(upb if buyout else 0)}",
            f"GL entry amount: {money(upb if buyout else 0)}", f"Cash paid: {money(upb if buyout else 0)}",
            "Ginnie Mae permission letter needed: No", "Modified while in pool: No",
            "Modification after buyout: None", "Partial claim used: No", "Re-pooled: No"]),
        "servicing_transfer": ("Servicing system investor change (dummy)", [
            f"Investor code: {r['investor_code']}", f"Effective date: {buyout.isoformat() if buyout else 'Pending'}"]),
        "payment_history": ("Payment history (dummy servicing extract)", [
            f"Days past due: {r.get('dpd') or 0}", f"12-month history (oldest first): {r.get('payment_history_12m')}",
            "History complete from origination: Yes", "Payments counted timely only within 30 days: Yes"]),
        "loss_mitigation": ("Loss mitigation evaluation (dummy)", [
            "Insurer waterfall order followed: Yes", "Live contact by day 36: Yes", "Written notice by day 45: Yes",
            "Decisions on time: Yes", "No dual tracking: Yes", "Forbearance or partial claim inside pool: None"]),
        "default_reports": ("Insurer default reporting (dummy)", ["Default reporting current: Yes",
                                                                 "Foreclosure milestones within deadlines: Yes"]),
        "hazard_policy": ("Homeowners insurance declarations (dummy)", [
            f"Policy period end: {(REVIEW_DATE + timedelta(days=180)).isoformat()}", "Force-placed insurance: None"]),
        "rating_rationale": ("Risk rating rationale (dummy)", [
            f"Rating: {r['risk_rating_name']}", "Guarantee considered in loss exposure: Yes",
            "Accrual consistent with guaranteed-loan policy: Yes"]),
    }


def write(loan_dir: Path, doc_type: str, title: str, lines: list[str]) -> dict:
    f = f"{doc_type}.pdf"
    c = canvas.Canvas(str(loan_dir / f), pagesize=LETTER)
    page(c, title, [f"Loan number: {loan_dir.name}", *lines])
    c.save()
    return {"doc_id": doc_type, "doc_type": doc_type, "file": f, "pages": 1}


def build(lid: str, r: dict, plants: dict, rng) -> int:
    loan_dir = DOCS / lid
    if not (loan_dir / "application.pdf").exists() and r.get("scheduled_payment"):
        build_loan(lid, dict(r, note_date=d(r["note_date"])), "clean", rng)   # income documents, shared format
    idx_path = loan_dir / "index.json"
    index = json.loads(idx_path.read_text())["documents"] if idx_path.exists() else []
    income = stated_income(loan_dir) or 0.0
    supported = paystub_run_rate(loan_dir) or income
    seg = r["segment"]
    docs = (residential_docs(r, lid, rng, income, supported) if seg == "Residential Mortgage"
            else home_equity_docs(r, lid, rng, income, supported) if seg == "Home Equity"
            else gnma_docs(r, lid, rng))
    if str(r.get("flood_cert_flag") or "").upper() != "Y":
        docs.pop("flood_determination", None)      # the tape says no flood certificate on file
    for p in plants["document_plants"]:
        if p["loan_id"] == lid and p["doc_type"] in docs:
            title, lines = docs[p["doc_type"]]
            out = []
            for ln in lines:
                label = ln.split(":", 1)[0]
                if label == p["field"]:
                    if "add_to_amount" in p:
                        amt = float(ln.split(":", 1)[1].replace("$", "").replace(",", "")) + p["add_to_amount"]
                        ln = f"{label}: {money(amt)}"
                    else:
                        ln = f"{label}: {p['value']}"
                out.append(ln)
            docs[p["doc_type"]] = (title, out)
    for m in plants["missing_documents"]:
        if m["loan_id"] == lid:
            docs.pop(m["doc_type"], None)
    keep = {e["doc_id"]: e for e in index if e["doc_type"] in ("application", "paystub", "w2")}
    for doc_type, (title, lines) in docs.items():
        keep[doc_type] = write(loan_dir, doc_type, title, lines)
    for old in loan_dir.glob("*.pdf"):
        if old.stem not in keep and old.name not in {e["file"] for e in keep.values()}:
            old.unlink()
    idx_path.write_text(json.dumps({"loan_id": lid, "documents": list(keep.values())}, indent=2))
    return len(keep)


def main():
    plants = yaml.safe_load((ROOT / "data/dummy_bank/plants.yaml").read_text())
    engine = QCEngine.from_settings(load_settings(), store_path=":memory:")
    rows = engine.population.rows()
    sample = [p.loan_id for a in engine.pack.audits for p in engine.plan_sample(a, REVIEW_DATE).picks]
    extra = [p["loan_id"] for p in plants["document_plants"]] + [m["loan_id"] for m in plants["missing_documents"]]
    existing = sorted(p.name for p in DOCS.iterdir() if p.is_dir())
    loans = sorted(set(sample) | set(extra) | set(existing))
    if "--sample" not in sys.argv:
        loans = sorted(rows)                       # the whole tape
    n = 0
    for lid in loans:
        n += build(lid, rows[lid], plants, random.Random(f"{SEED}-{lid}"))
    print(f"Built {n} documents for {len(loans)} loans in {DOCS.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.exit(main())
