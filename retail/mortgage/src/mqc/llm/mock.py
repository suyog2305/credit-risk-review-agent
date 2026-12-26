"""Mock model: a free, offline stand-in that reads pages with simple patterns.

It returns exactly the JSON shape a real model must return, so the whole pipeline
(tools, guardrail, rules, audit, bench) runs without any paid API key.
It proves the plumbing, not the AI: real reading quality is measured in live mode.
"""
from __future__ import annotations

import re

PATTERNS = {
    "application": [("stated_monthly_income", r"Total monthly income:\s*(\$[\d,]+\.\d{2})")],
    "paystub": [("pay_frequency", r"Pay frequency:\s*([A-Za-z\-]+)"),
                ("current_base_pay", r"Base pay \(current period\):\s*(\$[\d,]+\.\d{2})"),
                ("paystub_pay_date", r"Pay date:\s*(\d{4}-\d{2}-\d{2})")],
    "w2": [("w2_wages", r"Box 1 Wages, tips, other compensation:\s*([\d,]+\.\d{2})")],
}


class MockModel:
    name = "mock-extractor-v1"

    def __init__(self, inject_bad_citation: bool = False):
        self.inject_bad_citation = inject_bad_citation

    def extract_income(self, pages: list[dict]) -> dict:
        fields = []
        for p in pages:
            for line in p["text"].splitlines():
                for name, rx in PATTERNS.get(p["doc_type"], []):
                    m = re.search(rx, line)
                    if m:
                        fields.append({"name": name, "value": m.group(1), "doc_id": p["doc_id"],
                                       "page": p["page"], "quote": line.strip()})
        if self.inject_bad_citation and fields:
            fields[0] = {**fields[0], "quote": "Total monthly income: $99,999.99"}
        return {"fields": fields}


def _label_rx(label: str) -> str:
    return r"^\s*" + re.escape(label) + r"\s*:\s*(.+?)\s*$"


def extract_fields(self, pages: list[dict], fields: list[dict]) -> dict:
    """Generic stand-in for the extract_fields step: finds 'Label: value' lines on pages of the right type."""
    out = []
    for spec in fields:
        rx = re.compile(_label_rx(spec["label"]))
        for p in pages:
            want = spec.get("doc_type")
            if want and p.get("doc_type") not in (want if isinstance(want, list) else [want]):
                continue
            hit = next(((m, ln) for ln in p["text"].splitlines() if (m := rx.match(ln))), None)
            if hit:
                out.append({"name": spec["name"], "value": hit[0].group(1), "doc_id": p["doc_id"],
                            "page": p["page"], "quote": hit[1].strip()})
                break
    return {"fields": out}


MockModel.extract_fields = extract_fields


def draft_memo(self, loan: dict, findings: list[dict]) -> dict:
    """Stand-in drafter: one sentence per fact, built only from the findings it is given."""
    by_sev = {"eligibility": [], "moderate": [], "informational": []}
    for f in findings:
        if f["outcome"] in ("fail", "needs_review", "cured"):
            by_sev.setdefault(f["severity"], []).append(f)
    any_id = [findings[0]["id"]] if findings else []
    sections = {
        "loan_summary": [{"text": f"{loan['loan_id']} is a {loan['segment']} loan reviewed under the post-closing audit.",
                          "finding_ids": any_id}],
        "why_sampled": [{"text": f"It was sampled for: {loan['sample_reason']}.", "finding_ids": any_id}],
        "findings": [],
        "rating": [],
        "open_items": [],
    }
    for sev in ("eligibility", "moderate", "informational"):
        for f in by_sev.get(sev, []):
            word = {"fail": "failed", "needs_review": "needs a person", "cured": "was cured"}[f["outcome"]]
            sections["findings"].append({"text": f"{f['test_id']} ({sev}) {word}: {f['message']}.",
                                         "finding_ids": [f["id"]]})
    if not sections["findings"]:
        sections["findings"].append({"text": "Every test in force passed or did not apply.", "finding_ids": any_id})
    reasons = "; ".join(loan["rating_reasons"]) or "no finding moves it"
    sections["rating"].append({"text": f"Current rating is {loan['current_rating']}; suggested rating is "
                                       f"{loan['suggested_rating']} ({reasons}).", "finding_ids": any_id})
    for f in findings:
        if f["outcome"] == "needs_review":
            sections["open_items"].append({"text": f"L1 to review {f['test_id']}: {f['message']}.",
                                           "finding_ids": [f["id"]]})
    if self.inject_bad_citation and sections["findings"]:
        sections["findings"].append({"text": "The borrower also owes $48,250 on an undisclosed card.",
                                     "finding_ids": sections["findings"][0]["finding_ids"]})
    return {"sections": sections}


MockModel.draft_memo = draft_memo
