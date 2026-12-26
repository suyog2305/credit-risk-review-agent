"""Engine bench across all build steps, on the free mock model.

Gate:
  - every planted flag caught by its test (13 tape red flags, 2 file plants)
  - no wrong fails: no counted-severity fail on a loan with no plant
  - the same sample twice; the memo guardrail removes a made-up sentence
  - the outside-reviewer comparison finds the planted differences; the mock verifier's planted discrepancy shows
"""
from __future__ import annotations

import asyncio
import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from mqc.engine.memo import latest  # noqa: E402
from mqc.engine.outside import load_findings  # noqa: E402
from mqc.engine.wiring import connected_engine  # noqa: E402
from mqc.llm.mock import MockModel  # noqa: E402
from mqc.mock_bank.verifier import fulfil  # noqa: E402

DAY = date(2026, 11, 30)


async def main(settings_path=None) -> bool:
    key = yaml.safe_load((ROOT / "tests/bench/engine_answer_key.yaml").read_text())
    plants = yaml.safe_load((ROOT / "data/dummy_bank/plants.yaml").read_text())
    planted_loans = {e["loan_id"] for e in key["expected_fails"]} | \
        {p["loan_id"] for p in plants.get("reverification_plants", [])}
    outside = load_findings(ROOT / "data/dummy_bank/outside_review/outside_reviewer_findings.csv")
    extra = key["document_loans"] + [f["loan_id"] for f in outside]
    async with connected_engine(settings_path, store_path=":memory:", extra_loans=extra) as e:
        s1 = [(p.loan_id, p.reason) for p in e.plan_sample("post_closing", DAY).picks]
        s2 = [(p.loan_id, p.reason) for p in e.plan_sample("post_closing", DAY).picks]
        cid = await e.run_cycle("post_closing", DAY)
        await e.run_loans("post_closing", DAY, key["document_loans"], cycle_id=cid)
        counted = {n for n, s in e.pack.taxonomy.severities.items() if s.counts_toward_defect_rate}
        results = e.store.results(cid)
        fails = {(r["test_id"], r["loan_id"]) for r in results if r["outcome"] == "fail"}
        expected = {(x["test_id"], x["loan_id"]) for x in key["expected_fails"]}
        caught = expected & fails
        wrong = sorted({(r["test_id"], r["loan_id"]) for r in results if r["outcome"] == "fail"
                        and r["severity"] in counted and r["loan_id"] not in planted_loans})
        unsure = sorted({(r["test_id"], r["loan_id"]) for r in results if r["outcome"] == "needs_review"
                         and r["loan_id"] not in planted_loans})
        rv_plant = key["expected_reverification_discrepancy"]
        review = next(r for r in e.store.reviews(cid) if r["loan_id"] == rv_plant["loan_id"])
        e.order_reverification(review["review_id"], rv_plant["kind"])
        e.order_reverification(e.store.reviews(cid)[0]["review_id"], "voe")
        fulfil(e, cid, DAY)
        disc = [o for o in e.reverifications(cid) if o["discrepancy"]]
        rever_ok = len(disc) == 1 and disc[0]["review_id"] == review["review_id"]
        memos = 0
        for rv in e.store.reviews(cid):
            e.draft_memo(rv["review_id"])
            memos += 1
        cmp = await e.compare_outside_review("post_closing", DAY, "Dummy outside reviewer", outside)
        found = {(d["loan_id"], d["test_id"]) for d in cmp["differences"]}
        want = {(d["loan_id"], d["test_id"]) for d in key["expected_outside_differences"]}
    # every test on every loan on the tape: all have dummy files now, so nothing may come back wrong or unsure
    from mqc.engine.population import POPULATIONS  # noqa: F401
    all_loans = sorted(e.population.rows())
    async with connected_engine(settings_path, store_path=":memory:", extra_loans=all_loans) as e3:
        cid3 = await e3.run_loans("post_closing", DAY, all_loans)
        r3 = e3.store.results(cid3)
        full_fails = {(r["test_id"], r["loan_id"]) for r in r3 if r["outcome"] == "fail"}
        full_bad = [r for r in r3 if r["loan_id"] not in planted_loans and
                    (r["outcome"] == "needs_review" or (r["outcome"] == "fail" and r["severity"] in counted))]
        full_ok = expected <= full_fails and not full_bad
    async with connected_engine(settings_path, store_path=":memory:", mock=MockModel(inject_bad_citation=True)) as e2:
        cid2 = await e2.run_cycle("post_closing", DAY, run_judgment=False)
        target = next(r for r in e2.store.reviews(cid2) if r["loan_id"] == "LN-000064")
        e2.draft_memo(target["review_id"])
        removed = latest(e2, target["review_id"])["removed"]
        guard_ok = any("48,250" in r["text"] for r in removed)
    ok = (caught == expected and not wrong and s1 == s2 and guard_ok and want <= found and rever_ok and full_ok)
    print(f"planted flags caught      : {len(caught)}/{len(expected)} {sorted(expected - caught) or ''}")
    print(f"wrong fails               : {len(wrong)} {wrong or ''}")
    print(f"unsure on clean loans     : {len(unsure)}")
    print(f"sample repeatable         : {s1 == s2} ({len(s1)} loans)")
    print(f"whole tape ({len(all_loans)} loans)    : {len(expected & full_fails)}/{len(expected)} planted caught, "
          f"{len(full_bad)} wrong or unsure on clean loans")
    print(f"memos drafted             : {memos}")
    print(f"memo guardrail            : {'removed the made-up sentence' if guard_ok else 'MISSED'}")
    print(f"outside differences found : {len(want & found)}/{len(want)}")
    print(f"reverification            : {'planted discrepancy found' if rever_ok else 'MISSED'}")
    print("gate                      :", "PASS" if ok else "FAIL")
    return ok


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
