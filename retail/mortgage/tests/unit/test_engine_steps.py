"""QC engine steps 4 to 13: conditions, document reader, memo, responses, reverification, reports,
audit types, outside reviewer comparison and the reviewer screen."""
import asyncio
from datetime import date

import pytest

from mqc.engine.conditions import business_days_between, evaluate
from mqc.engine.memo import guard, latest
from mqc.engine.outside import load_findings
from mqc.engine.web import create_app
from mqc.engine.wiring import connected_engine
from mqc.config import REPO_ROOT
from mqc.mock_bank.verifier import fulfil

DAY = date(2026, 11, 30)
OUTSIDE = REPO_ROOT / "data/dummy_bank/outside_review/outside_reviewer_findings.csv"


@pytest.fixture(scope="module")
def world():
    """One connected engine with a full cycle, shared by the tests below (all in memory)."""
    loop = asyncio.new_event_loop()
    extra = ["LN-000052", "LN-000077", "LN-000069"] + [f["loan_id"] for f in load_findings(OUTSIDE)]
    cm = connected_engine(store_path=":memory:", extra_loans=extra)
    engine = loop.run_until_complete(cm.__aenter__())
    cid = loop.run_until_complete(engine.run_cycle("post_closing", DAY))
    yield engine, cid, loop
    loop.run_until_complete(cm.__aexit__(None, None, None))
    loop.close()


def _result(engine, cid, loan, test):
    return next(r for r in engine.store.results(cid) if r["loan_id"] == loan and r["test_id"] == test)


# ---- conditions ---------------------------------------------------------------------------------

def test_conditions_pass_fail_na_and_missing():
    env = {"tape": {"dpd": 95, "zone": "AE"}, "doc": {"amount": "$1,000.00"}, "policy": {"limit": 90}, "docs": []}
    assert evaluate([], [{"left": "tape.dpd", "op": ">=", "right": "policy.limit"}], env)[0] == "pass"
    assert evaluate([], [{"left": "doc.amount", "op": "within_abs", "right": 1000.4, "abs": 1}], env)[0] == "pass"
    assert evaluate([{"left": "tape.zone", "op": "starts_with_any", "right": ["X"]}], [], env)[0] == "not_applicable"
    out, msg, _ = evaluate([], [{"left": "doc.missing", "op": "==", "right": 1}], env)
    assert out == "needs_review" and "doc.missing" in msg
    when = [{"left": "tape.dpd", "op": "<", "right": 30, "when": [{"left": "tape.zone", "op": "==", "right": "X"}]}]
    assert evaluate([], when, env)[0] == "pass"            # the requirement doesn't apply in zone AE


def test_business_days():
    assert business_days_between(date(2026, 11, 27), date(2026, 12, 2)) == 3   # Fri -> Wed


# ---- document reader and plants -----------------------------------------------------------------

def test_document_tests_cite_pages_and_catch_file_plants(world):
    engine, cid, loop = world
    r2 = _result(engine, cid, "LN-000031", "R2")
    assert r2["outcome"] == "fail" and "note amount" in r2["message"]
    cites = engine.store.citations(r2["result_id"])
    assert any(c["doc_id"] == "note" and "Principal amount" in c["quote"] for c in cites)
    assert _result(engine, cid, "LN-000033", "R1")["outcome"] == "fail"
    assert _result(engine, cid, "LN-000033", "R22")["outcome"] == "needs_review"


def test_occupancy_plant_needs_the_credit_report(world):
    engine, cid, loop = world
    tcid = loop.run_until_complete(engine.run_loans("post_closing", DAY, ["LN-000069"]))
    r = _result(engine, tcid, "LN-000069", "R25")
    assert r["outcome"] == "fail" and any(c["doc_id"] == "credit_report" for c in engine.store.citations(r["result_id"]))


def test_tests_that_do_not_apply_need_no_documents(world):
    engine, cid, loop = world
    r = _result(engine, cid, "LN-000018", "H16")        # a HELOC: the term-loan TRID test doesn't apply
    assert r["outcome"] == "not_applicable"


# ---- memo ---------------------------------------------------------------------------------------

def test_memo_is_drafted_from_findings_with_a_suggested_rating(world):
    engine, cid, loop = world
    rv = next(r for r in engine.store.reviews(cid) if r["loan_id"] == "LN-000064")
    engine.draft_memo(rv["review_id"])
    m = latest(engine, rv["review_id"])
    assert m["suggested_rating_name"] == "Substandard" and not m["removed"]
    text = " ".join(t["text"] for s in m["body"]["sections"] for t in s["sentences"])
    assert "R36" in text and m["body"]["collateral_questionnaire"]
    engine.edit_memo(rv["review_id"], "L1 reviewer", {"rating": ["Agree with Substandard."]}, "tightened wording")
    assert latest(engine, rv["review_id"])["version"] == 2


def test_memo_guardrail_drops_unsupported_sentences():
    findings = {"RES-1": {"message": "rated 2 but the floor is 3", "values": {"dpd": 107}, "test_id": "R36"}}
    kept, removed = guard({"findings": [{"text": "R36 failed at 107 days.", "finding_ids": ["RES-1"]},
                                        {"text": "Balance is $48,250.", "finding_ids": ["RES-1"]},
                                        {"text": "No source here.", "finding_ids": []}]}, findings, "")
    assert [s["text"] for s in kept["findings"]] == ["R36 failed at 107 days."] and len(removed) == 2


# ---- responses, cures, reverification, action plans, reports -------------------------------------

def test_cure_moves_the_net_rate_and_keeps_the_gross(world, tmp_path):
    engine, cid, loop = world
    before = engine.summary(cid)["defects"]
    r = _result(engine, cid, "LN-000031", "R2")
    engine.respond(r["result_id"], "cure", "Dummy closer", "closing", "Corrected note attached",
                   b"%PDF-1.4 dummy", "corrected note.pdf", str(tmp_path))
    engine.decide(r["review_id"], "cure_accepted", "L1 reviewer", "corrected note matches the system", r["result_id"])
    r5 = _result(engine, cid, "LN-000031", "R5")
    engine.decide(r5["review_id"], "l1_override", "L1 reviewer", "AUS rerun on the corrected amount in file",
                  r5["result_id"], new_outcome="pass")
    after = engine.summary(cid)["defects"]
    assert after["gross_defect_rate_pct"] == before["gross_defect_rate_pct"]
    assert after["defective_loans_net"] == before["defective_loans_net"] - 1
    assert list(tmp_path.rglob("*corrected*"))


def test_reverification_and_action_plan_report(world):
    engine, cid, loop = world
    rv = next(r for r in engine.store.reviews(cid) if r["loan_id"] == "LN-000059")
    engine.order_reverification(rv["review_id"], "appraisal_field_review")
    fulfil(engine, cid, DAY)
    assert any(o["discrepancy"] for o in engine.reverifications(cid))
    engine.add_action_plan("Rating not refreshed after delinquency", 50, "Credit admin (dummy)", "2027-03-31",
                           category="credit", training="Rating policy refresher", baseline_rate_pct=10)
    rep = engine.report(cid)
    plan = rep["action_plans"][0]
    assert plan["target_rate_pct"] == 5.0 and plan["current_rate_pct"] is not None
    assert rep["reverification"]["discrepancies"] >= 1 and rep["top_defects"]


def test_other_audit_types_run_from_config(world):
    engine, cid, loop = world
    for audit in ("pre_funding", "hmda", "trid"):
        tests = {t.id for seg in engine.pack.audit(audit).audit.segments
                 for t in engine.pack.tests_for(audit, seg, DAY)}
        assert tests and all(audit in t.audit_types for _, t in engine.pack.audit(audit).tests if t.id in tests)
    assert {t.id for t in engine.pack.tests_for("hmda", "Residential Mortgage", DAY)} == {"R34"}


def test_outside_reviewer_comparison_lists_differences(world):
    engine, cid, loop = world
    out = loop.run_until_complete(engine.compare_outside_review("post_closing", DAY, "Dummy outside reviewer",
                                                                load_findings(OUTSIDE)))
    diffs = {(d["loan_id"], d["test_id"]) for d in out["differences"]}
    assert {("LN-000001", "R29"), ("LN-000064", "R36")} <= diffs and out["agree"] >= 4


# ---- reviewer screen ----------------------------------------------------------------------------

def test_reviewer_screen_worksheet_signoff_and_response(world, tmp_path):
    from starlette.testclient import TestClient
    engine, cid, loop = world
    client = TestClient(create_app(engine, uploads_dir=str(tmp_path)))
    home = client.get("/")
    assert home.status_code == 200 and "LN-000064" in home.text and "Dummy data only" in home.text
    rv = next(r for r in engine.store.reviews(cid) if r["loan_id"] == "LN-000064")
    page = client.get(f"/review/{rv['review_id']}")
    assert "R36" in page.text and "dot r" in page.text
    r = client.post(f"/review/{rv['review_id']}/decide",
                    data={"kind": "l1_agree", "actor": "L1 reviewer", "reason": "agree with the findings"},
                    follow_redirects=False)
    assert r.status_code == 303
    assert "L1 signed" in client.get(f"/review/{rv['review_id']}").text
    bad = client.post(f"/review/{rv['review_id']}/decide", data={"kind": "l2_agree", "actor": "L2", "reason": " "})
    assert bad.status_code == 400
    res = _result(engine, cid, "LN-000064", "R36")
    up = client.post(f"/respond/{res['result_id']}", data={"kind": "rebuttal", "responder": "Dummy officer",
                     "team": "credit", "text": "Rating was updated after the tape date"},
                     files={"document": ("memo.txt", b"dummy rebuttal", "text/plain")}, follow_redirects=False)
    assert up.status_code == 303 and "Rating was updated" in client.get(f"/respond/{res['result_id']}").text
    cite = engine.store.citations(_result(engine, cid, "LN-000031", "R2")["result_id"])[0]
    rv31 = next(r for r in engine.store.reviews(cid) if r["loan_id"] == "LN-000031")
    pg = client.get(f"/page/{rv31['review_id']}/{cite['doc_id']}/{cite['page']}", params={"q": cite["quote"]})
    assert pg.status_code == 200 and "<mark>" in pg.text
    assert "QC dashboard" in client.get("/dashboard").text and client.get("/report.csv").status_code == 200
    assert "<script" not in client.get(f"/respond/{res['result_id']}").text
