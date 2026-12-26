"""Checks that need only tape and servicing data, so they can run on every loan in the population."""
from __future__ import annotations

from datetime import date

from mqc.engine.checks import CheckOutcome, missing
from mqc.engine.registry import CHECKS


def _bucket(dpd: int, buckets: list[dict]) -> dict:
    for b in buckets:
        if dpd >= b["dpd_from"] and (b["dpd_to"] is None or dpd <= b["dpd_to"]):
            return b
    raise ValueError(f"no delinquency bucket covers {dpd} days past due")


@CHECKS.register("rating_floor_by_dpd")
def rating_floor_by_dpd(facts, policy, params):
    if gap := missing(facts, ["risk_rating_code", "dpd"]):
        return CheckOutcome("needs_review", f"missing {', '.join(gap)}")
    b = _bucket(int(facts["dpd"]), policy["delinquency_buckets"])
    vals = {"dpd": facts["dpd"], "bucket": b["bucket"], "risk_rating_code": facts["risk_rating_code"],
            "rating_floor_code": b["rating_floor_code"]}
    if int(facts["risk_rating_code"]) < b["rating_floor_code"]:
        return CheckOutcome("fail", f"rated {facts['risk_rating_code']} but the floor for {b['bucket']} is "
                                    f"{b['rating_floor_code']}", vals)
    return CheckOutcome("pass", "rating at or worse than the floor", vals)


@CHECKS.register("rerated_after_fico_drop")
def rerated_after_fico_drop(facts, policy, params):
    if gap := missing(facts, ["fico_original", "fico_refresh"]):
        return CheckOutcome("needs_review", f"missing {', '.join(gap)}")
    drop = int(facts["fico_original"]) - int(facts["fico_refresh"])
    trigger = policy["fico_drop_trigger_points"]
    vals = {"fico_original": facts["fico_original"], "fico_refresh": facts["fico_refresh"], "drop": drop,
            "trigger": trigger}
    if drop < trigger:
        return CheckOutcome("not_applicable", f"FICO drop {drop} is below the {trigger}-point trigger", vals)
    if gap := missing(facts, ["risk_rating_code", "risk_rating_date", "fico_refresh_date"]):
        return CheckOutcome("needs_review", f"missing {', '.join(gap)}", vals)
    rated_on = date.fromisoformat(str(facts["risk_rating_date"])[:10])
    refreshed_on = date.fromisoformat(str(facts["fico_refresh_date"])[:10])
    escalated = int(facts["risk_rating_code"]) > 1
    vals.update(risk_rating_code=facts["risk_rating_code"], risk_rating_date=str(rated_on),
                fico_refresh_date=str(refreshed_on))
    if rated_on > refreshed_on or escalated:
        return CheckOutcome("pass", "re-rated or escalated after the FICO drop", vals)
    return CheckOutcome("fail", f"FICO fell {drop} points and the loan was not re-rated or escalated", vals)


@CHECKS.register("nonaccrual_at_dpd")
def nonaccrual_at_dpd(facts, policy, params):
    if gap := missing(facts, ["dpd", "accrual_status"]):
        return CheckOutcome("needs_review", f"missing {', '.join(gap)}")
    limit = policy["nonaccrual_dpd"]
    vals = {"dpd": facts["dpd"], "accrual_status": facts["accrual_status"], "nonaccrual_dpd": limit}
    if int(facts["dpd"]) < limit:
        return CheckOutcome("not_applicable", f"below {limit} days past due", vals)
    if str(facts["accrual_status"]).strip().lower() == "nonaccrual":
        return CheckOutcome("pass", "on nonaccrual", vals)
    return CheckOutcome("fail", f"{facts['dpd']} days past due but still accruing", vals)


@CHECKS.register("flood_coverage_in_high_risk_zone")
def flood_coverage_in_high_risk_zone(facts, policy, params):
    if gap := missing(facts, ["flood_zone"]):
        return CheckOutcome("needs_review", f"missing {', '.join(gap)}")
    zone = str(facts["flood_zone"]).strip().upper()
    high = any(zone.startswith(p) for p in policy["high_risk_flood_zone_prefixes"])
    vals = {"flood_zone": facts["flood_zone"], "flood_cert_flag": facts.get("flood_cert_flag"),
            "flood_insurance_flag": facts.get("flood_insurance_flag")}
    if not high:
        return CheckOutcome("not_applicable", f"zone {facts['flood_zone']} is not high-risk", vals)
    lacking = [n for n in ("flood_cert_flag", "flood_insurance_flag") if str(facts.get(n) or "").upper() != "Y"]
    if lacking:
        return CheckOutcome("fail", f"high-risk zone {facts['flood_zone']} without "
                                    + " and ".join(n.replace("_flag", "").replace("_", " ") for n in lacking), vals)
    return CheckOutcome("pass", "certificate and insurance on file", vals)


@CHECKS.register("conditions")
def conditions_check(facts, policy, params):
    """Generic rule check driven by the catalogue entry's applies_when / require lists."""
    from mqc.engine.conditions import evaluate
    if not params.get("require"):
        return CheckOutcome("needs_review", "no conditions configured for this test")
    from mqc.engine.compute import COMPUTE
    from mqc.engine.conditions import resolve
    env = {"tape": dict(facts), "policy": policy, "doc": {}, "docs": facts.get("_documents", [])}
    for c in params.get("compute", []):
        env["tape"][c["name"]] = COMPUTE.get(c["fn"])(*[resolve(a, env) for a in c.get("args", [])])
    outcome, message, values = evaluate(params.get("applies_when", []), params.get("require", []), env)
    return CheckOutcome(outcome, message, values or {"checked": True})


@CHECKS.register("required_documents_present")
def required_documents_present(facts, policy, params):
    """File check: every document type the segment's checklist requires is in the file index."""
    have = facts.get("_documents")
    if have is None:
        return CheckOutcome("needs_review", "no document index for this loan")
    need = params.get("documents", [])
    if not need:
        return CheckOutcome("needs_review", "no required document list configured")
    missing = [t for t in need if t not in have]
    vals = {"required": len(need), "found": len(need) - len(missing), "missing": missing}
    if missing:
        return CheckOutcome("fail", "missing from the file: " + ", ".join(missing), vals)
    return CheckOutcome("pass", f"all {len(need)} required documents present", vals)


@CHECKS.register("gnma_three_months_delinquent_at_buyout")
def gnma_three_months_delinquent_at_buyout(facts, policy, params):
    """G2: on the buyout date the loan was due but unpaid for three consecutive months (code 3 = 90+ DPD)."""
    from mqc.engine.compute import max_history_code_before
    if not facts.get("buyout_date"):
        return CheckOutcome("not_applicable", "buyout not yet completed")
    if gap := missing(facts, ["payment_history_12m"]):
        return CheckOutcome("needs_review", f"missing {', '.join(gap)}")
    worst = max_history_code_before(facts["payment_history_12m"], params.get("history_start", "2025-12-01"),
                                    facts["buyout_date"])
    vals = {"buyout_date": facts["buyout_date"], "payment_history_12m": facts["payment_history_12m"],
            "worst_code_before_buyout": worst, "required_code": params.get("required_code", 3)}
    if worst is None:
        return CheckOutcome("needs_review", "payment history does not cover the months before the buyout", vals)
    if worst >= params.get("required_code", 3):
        return CheckOutcome("pass", "three or more payments unpaid before the buyout", vals)
    return CheckOutcome("fail", f"worst delinquency before the buyout was code {worst}, below 90+ days", vals)


@CHECKS.register("history_matches_dpd")
def history_matches_dpd(facts, policy, params):
    """R35/H19: the latest month in the payment history agrees with the system's days-past-due bucket."""
    if gap := missing(facts, ["payment_history_12m", "dpd"]):
        return CheckOutcome("needs_review", f"missing {', '.join(gap)}")
    code = int(str(facts["payment_history_12m"])[-1])
    dpd = int(facts["dpd"])
    expected = 0 if dpd < 30 else 1 if dpd < 60 else 2 if dpd < 90 else 3 if dpd < 120 else 4
    vals = {"latest_history_code": code, "dpd": dpd, "expected_code": expected}
    if code == expected:
        return CheckOutcome("pass", "history and system days past due agree", vals)
    return CheckOutcome("fail", f"history shows code {code} but {dpd} days past due means code {expected}", vals)
