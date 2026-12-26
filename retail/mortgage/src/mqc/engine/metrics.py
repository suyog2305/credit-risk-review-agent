"""Defect rates and the human queue, computed from the findings store only."""
from __future__ import annotations

from mqc.engine.models import Taxonomy


def defect_summary(store, cycle_id: str, taxonomy: Taxonomy, target_net_pct: float | None = None) -> dict:
    reviews = store.reviews(cycle_id)
    results = store.results(cycle_id, scope="sample")
    effective = store.effective_outcomes(cycle_id)
    counts = {n for n, s in taxonomy.severities.items() if s.counts_toward_defect_rate}
    gross_loans, net_loans, by_cat_gross, by_cat_net = set(), set(), {}, {}
    for r in results:
        if r["severity"] not in counts:
            continue
        if r["outcome"] == "fail":
            gross_loans.add(r["loan_id"])
            by_cat_gross[r["category"]] = by_cat_gross.get(r["category"], 0) + 1
        if effective[r["result_id"]] == "fail":
            net_loans.add(r["loan_id"])
            by_cat_net[r["category"]] = by_cat_net.get(r["category"], 0) + 1
    n = len(reviews)
    pct = (lambda k: round(100 * k / n, 1) if n else 0.0)
    out = {"loans_reviewed": n, "defective_loans_gross": len(gross_loans), "defective_loans_net": len(net_loans),
           "gross_defect_rate_pct": pct(len(gross_loans)), "net_defect_rate_pct": pct(len(net_loans)),
           "failed_tests_by_category_gross": by_cat_gross, "failed_tests_by_category_net": by_cat_net,
           "needs_review": sum(1 for r in results if effective[r["result_id"]] == "needs_review")}
    if target_net_pct is not None:
        out["target_net_pct"] = target_net_pct
        out["net_rate_within_target"] = out["net_defect_rate_pct"] <= target_net_pct
    return out


def human_queue(store, cycle_id: str, taxonomy: Taxonomy) -> list[dict]:
    """Results a person must look at: unsure answers, and fails of a severity that always goes to a person."""
    effective = store.effective_outcomes(cycle_id)
    q = []
    for r in store.results(cycle_id, scope="sample"):
        eff = effective[r["result_id"]]
        sev = taxonomy.severities[r["severity"]]
        why = ("needs review" if eff == "needs_review"
               else f"{r['severity']} failure" if eff == "fail" and sev.sends_to_human else None)
        if why:
            q.append({"loan_id": r["loan_id"], "test_id": r["test_id"], "why": why, "message": r["message"],
                      "result_id": r["result_id"]})
    return q
