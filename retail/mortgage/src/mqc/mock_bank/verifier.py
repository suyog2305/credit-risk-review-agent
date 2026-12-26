"""Mock outside verifier: answers reverification orders with dummy results.

Employment, assets and tax transcripts come back matching the tape; an appraisal field review comes back
at the tape value unless data/dummy_bank/plants.yaml plants a difference. Dummy data only.
"""
from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]


def fulfil(engine, cycle_id: str, review_date, plants_path: Path = ROOT / "data/dummy_bank/plants.yaml") -> int:
    plants = yaml.safe_load(plants_path.read_text()).get("reverification_plants", [])
    tol = engine.pack.policy_for(review_date).values.get("field_review_value_tolerance_pct", 10)
    facts = engine.facts(review_date)
    reviews = {r["review_id"]: r for r in engine.store.reviews(cycle_id)}
    n = 0
    for o in engine.reverifications(cycle_id):
        if o["status"] != "ordered":
            continue
        loan = reviews[o["review_id"]]["loan_id"]
        f = facts[loan]
        if o["kind"] == "appraisal_field_review":
            change = next((p["value_change_pct"] for p in plants if p["loan_id"] == loan and p["kind"] == o["kind"]), 0)
            original = float(f["original_appraised_value"])
            value = round(original * (1 + change / 100), 2)
            result = {"original_value": original, "field_review_value": value, "change_pct": change}
            discrepancy = abs(change) > tol
        elif o["kind"] == "voe":
            result, discrepancy = {"employment_status": "Active", "matches_file": True}, False
        elif o["kind"] == "voa":
            result, discrepancy = {"balances_match_statements": True}, False
        else:
            result, discrepancy = {"transcripts_match_returns": True}, False
        engine.receive_reverification(o["order_id"], result, discrepancy)
        n += 1
    return n
