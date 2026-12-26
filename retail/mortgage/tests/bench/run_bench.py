"""Test bench: runs the income-check agent on every loan in the answer key and scores it.

Gate for this slice: both planted income red flags caught, right pages cited,
no clean loan wrongly failed, nothing thrown out by the guardrail.
Run from the repo root:  PYTHONPATH=src python tests/bench/run_bench.py
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import yaml

from mqc.runner import review

KEY = Path(__file__).with_name("answer_key.yaml")


def cites_ok(finding, req) -> bool:
    got = {(c["doc_id"], c["page"]) for c in finding.get("citations", [])}
    return all(tuple(x) in got for x in req["all_of"]) and any(tuple(x) in got for x in req["any_of"])


def score(key, findings):
    by_id = {f["loan_id"]: f for f in findings}
    rows, caught, pages_ok, wrong_fails, rejected = [], 0, 0, 0, 0
    flags = [l for l in key["loans"] if l["expected"] == "fail"]
    for l in key["loans"]:
        f = by_id[l["loan_id"]]
        rejected += f["result"] == "rejected"
        if l["expected"] == "fail":
            hit = f["result"] == "fail"
            caught += hit
            pages_ok += hit and cites_ok(f, l["required_citations"])
        elif f["result"] == "fail":
            wrong_fails += 1
        rows.append((l["loan_id"], l["kind"], l["expected"], f["result"], f.get("variance_pct")))
    passed = (caught == len(flags) and pages_ok == len(flags) and wrong_fails == 0 and rejected == 0)
    return {"red_flags_caught": f"{caught}/{len(flags)}", "right_pages_cited": f"{pages_ok}/{len(flags)}",
            "clean_loans_wrongly_failed": wrong_fails, "findings_rejected_by_guardrail": rejected,
            "gate": "PASS" if passed else "FAIL"}, rows


async def main(settings_path=None, transport=None):
    key = yaml.safe_load(KEY.read_text())
    findings, usage, audit = await review([l["loan_id"] for l in key["loans"]], settings_path, transport)
    s, rows = score(key, findings)
    audit.log("bench_run", exam=key["exam"], **s)
    print(f"{'loan':<11}{'kind':<10}{'expected':<10}{'got':<14}{'variance %':>10}{'tokens':>9}{'est $':>10}")
    for lid, kind, exp, got, var in rows:
        u = usage.get(lid, {})
        tok = u.get("input_tokens", 0) + u.get("output_tokens", 0)
        print(f"{lid:<11}{kind:<10}{exp:<10}{got:<14}{'' if var is None else var:>10}{tok:>9}{u.get('est_cost_usd', 0):>10.4f}")
    print()
    for k, v in s.items():
        print(f"{k.replace('_', ' '):<34}{v}")
    print(f"{'audit run id':<34}{audit.run_id}")
    return s["gate"] == "PASS"


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
