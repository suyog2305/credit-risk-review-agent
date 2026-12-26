"""Outside reviewer comparison: re-run our tests on loans another reviewer audited and list every
difference, so it can be followed up. Those loans get no sample reason: they come from the outside list."""
from __future__ import annotations

import csv
from pathlib import Path


def load_findings(path: str | Path) -> list[dict]:
    with open(path, newline="") as f:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]


async def compare(engine, audit_type, review_date, reviewer: str, findings: list[dict]) -> dict:
    loans = sorted({f["loan_id"] for f in findings})
    cycle_id = await engine.run_loans(audit_type, review_date, loans, scope="outside_review")
    for f in findings:
        engine.store.add_row("outside_finding", "OUT", key="outside_id", cycle_id=cycle_id, reviewer=reviewer, loan_id=f["loan_id"],
                             test_id=f["test_id"], outcome=f["outcome"].lower(), note=f.get("note"))
    ours = {(r["loan_id"], r["test_id"]): r for r in engine.store.results(cycle_id, scope="outside_review")}
    theirs = {(f["loan_id"], f["test_id"]): f["outcome"].lower() for f in findings}
    agree, differ = [], []
    for key, out in sorted(theirs.items()):
        mine = ours.get(key)
        row = {"loan_id": key[0], "test_id": key[1], "outside": out, "ours": mine["outcome"] if mine else "not run",
               "our_message": mine["message"] if mine else None}
        (agree if mine and mine["outcome"] == out else differ).append(row)
    extra = [{"loan_id": k[0], "test_id": k[1], "outside": "not reported", "ours": "fail", "our_message": r["message"]}
             for k, r in sorted(ours.items()) if r["outcome"] == "fail" and k not in theirs]
    engine._log("outside_review_compared", cycle_id=cycle_id, reviewer=reviewer, agree=len(agree),
                differ=len(differ) + len(extra))
    return {"cycle_id": cycle_id, "reviewer": reviewer, "loans": loans, "agree": len(agree),
            "differences": differ + extra}
