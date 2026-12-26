"""Reports from the findings store only: defect rates before and after cures, trends, top defects,
timeliness, responses, reverification and corrective action progress."""
from __future__ import annotations

import csv
import io
import json
from collections import Counter, defaultdict
from datetime import date, timedelta

from mqc.engine.metrics import defect_summary


def build_report(engine, cycle_id: str | None = None) -> dict:
    cycles = engine.store.q("SELECT * FROM cycle ORDER BY review_date, created_at")
    sample_cycles = [c for c in cycles if engine.store.q("SELECT 1 FROM review WHERE cycle_id = ? LIMIT 1", c["cycle_id"])]
    if cycle_id is None and sample_cycles:
        cycle_id = sample_cycles[-1]["cycle_id"]
    tax = engine.pack.taxonomy
    trend = defaultdict(list)
    for c in sample_cycles:
        s = defect_summary(engine.store, c["cycle_id"], tax)
        trend[c["review_date"][:7]].append(s)
    monthly = [{"month": m, "loans_reviewed": sum(x["loans_reviewed"] for x in v),
                "gross_defect_rate_pct": _avg(v, "gross_defect_rate_pct"),
                "net_defect_rate_pct": _avg(v, "net_defect_rate_pct")} for m, v in sorted(trend.items())]
    if cycle_id is None:
        return {"monthly_trend": monthly}

    cyc = engine.store.cycle(cycle_id)
    plan = engine.pack.audit(cyc["audit_type"])
    summary = defect_summary(engine.store, cycle_id, tax, plan.audit.defect_rate.target_net_pct)
    results = engine.store.results(cycle_id, scope="sample")
    effective = engine.store.effective_outcomes(cycle_id)
    counted = {n for n, s in tax.severities.items() if s.counts_toward_defect_rate}
    top = Counter(r["test_id"] for r in results if r["outcome"] == "fail" and r["severity"] in counted)
    by_sub = Counter(f"{r['category']}/{r['subcategory']}" for r in results
                     if effective[r["result_id"]] == "fail" and r["severity"] in counted)
    rd = date.fromisoformat(cyc["review_date"])
    t = plan.audit.timelines
    responses = engine.store.q("""SELECT r.* FROM response r JOIN review v USING (review_id) WHERE v.cycle_id = ?""",
                               cycle_id)
    answered = {r["result_id"] for r in responses}
    open_defects = [r for r in results if effective[r["result_id"]] == "fail" and r["result_id"] not in answered]
    rever = engine.reverifications(cycle_id)
    plans = _action_plans(engine, results, effective, counted, len(engine.store.reviews(cycle_id)))
    return {
        "cycle": {k: cyc[k] for k in ("cycle_id", "audit_type", "review_date", "pack_fingerprint", "policy_version")},
        "defects": summary,
        "top_defects": [{"test_id": k, "failed_loans": v} for k, v in top.most_common(10)],
        "net_defects_by_subcategory": dict(by_sub.most_common()),
        "timeliness": {"results_due": (rd + timedelta(days=t.results_due_days)).isoformat(),
                       "cycle_due": (rd + timedelta(days=t.cycle_due_days)).isoformat()},
        "responses": {"received": len(responses), "defects_without_response": len(open_defects)},
        "reverification": {"orders": len(rever), "received": sum(1 for r in rever if r["status"] == "received"),
                           "discrepancies": sum(1 for r in rever if r["discrepancy"]),
                           "by_kind": dict(Counter(r["kind"] for r in rever))},
        "action_plans": plans,
        "monthly_trend": monthly,
        "population_scan_fails": len([r for r in engine.store.results(cycle_id, scope="population_scan")
                                      if r["outcome"] == "fail"]),
    }


def _avg(v, k):
    return round(sum(x[k] for x in v) / len(v), 1) if v else 0.0


def _action_plans(engine, results, effective, counted, n_loans) -> list[dict]:
    rows = engine.store.q("SELECT * FROM action_plan ORDER BY created_at, rowid")
    latest = {}
    for r in rows:
        latest[r["plan_id"]] = r
    out = []
    for p in latest.values():
        hit = {r["loan_id"] for r in results if effective[r["result_id"]] == "fail" and r["severity"] in counted
               and ((p["test_id"] and r["test_id"] == p["test_id"]) or (p["category"] and r["category"] == p["category"]))}
        current = round(100 * len(hit) / n_loans, 1) if n_loans else 0.0
        target = None if p["baseline_rate_pct"] is None else round(p["baseline_rate_pct"] * (1 - p["target_reduction_pct"] / 100), 1)
        out.append({"plan_id": p["plan_id"], "targets": p["test_id"] or p["category"], "root_cause": p["root_cause"],
                    "owner": p["owner"], "due_date": p["due_date"], "training": p["training"], "status": p["status"],
                    "baseline_rate_pct": p["baseline_rate_pct"], "target_rate_pct": target, "current_rate_pct": current,
                    "on_track": None if target is None else current <= target})
    return out


def to_csv(report: dict) -> str:
    """Flat CSV of the headline numbers and top defects, for a spreadsheet."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["metric", "value"])
    for k, v in report.get("defects", {}).items():
        if not isinstance(v, dict):
            w.writerow([k, v])
    for t in report.get("top_defects", []):
        w.writerow([f"top_defect:{t['test_id']}", t["failed_loans"]])
    for m in report.get("monthly_trend", []):
        w.writerow([f"net_defect_rate:{m['month']}", m["net_defect_rate_pct"]])
    return buf.getvalue()


def to_json(report: dict) -> str:
    return json.dumps(report, indent=2, default=str)
