"""Phase 5 graph tests: pass0 stop, pauses, resume, bounded retry, grade change loop, persistence.

Uses the fake LLM, so no network calls. The graph, checkpointer and interrupts are real.
"""

import json
from pathlib import Path

import pytest

from creditlens.agents.schemas import ClassifyOut, CriticOut, ExtractOut, NarrativeOut, CitedValue
from creditlens.graph import ReviewRunner
from creditlens.models import ReviewState
from tests.fakes import FakeLLM, ground_truth_extract
from tests.test_agents import CLEAN_CASE_02

SYNTH = Path(__file__).resolve().parents[1] / "data" / "synthetic"

CLASSIFY = {
    "case_01": ClassifyOut(property_type="hotel", collateral_type="improved_property",
                           stage="stabilized", guaranty_is_partial_or_limited=False),
    "case_02": ClassifyOut(property_type="retail_anchored", collateral_type="improved_property",
                           stage="stabilized", guaranty_is_partial_or_limited=True,
                           guaranty_covers_full_exposure=False),
    "case_03": ClassifyOut(property_type="multifamily", collateral_type="improved_property",
                           stage="lease_up", guaranty_is_partial_or_limited=False),
    "case_04": ClassifyOut(property_type="office", collateral_type="improved_property",
                           stage="stabilized", guaranty_is_partial_or_limited=False),
}

NARRATIVE = {
    "case_01": NarrativeOut(
        overview="Lakeview Suites LLC is a hotel facility with an 18,000 commitment, of which 17,400 is outstanding.",
        financial_performance="Trailing DSCR is 1.41x on a stabilized basis, above the 1.30x minimum for a recourse hotel.",
        collateral_guaranty="Loan-to-value is 64.3% against a 70% limit. Supervisory loan-to-value is 64.3% against 85%. "
                            "Collateral coverage is 1.17x.",
        policy_exceptions="No policy exceptions were identified.",
        rating_validation="Hotel, recourse. The governing test is trailing DSCR, which passes the minimum.",
        conclusion="Risk grade: 4-Acceptable, in line with the bank grade. Debt yield of 14.4% is for monitoring only.",
    ),
    "case_02": NarrativeOut(**CLEAN_CASE_02),
    "case_03": NarrativeOut(
        overview="Maple Ridge Apartments LLC is a multifamily facility with a 20,000 commitment, of which 19,000 is outstanding.",
        financial_performance="Governing DSCR is 1.25x on a stabilized basis, above the 1.20x minimum for a recourse multifamily loan.",
        collateral_guaranty="Loan-to-value is 74.1% against an 80% limit.",
        policy_exceptions="No policy exceptions were identified.",
        rating_validation="Multifamily, recourse. The governing test is the stabilized DSCR under the lease-up basis, "
                          "which is on plan and carried by the interest reserve.",
        conclusion="Risk grade: 4W-Acceptable/Weak, an upgrade of 2 notches from the bank grade. The lease-up is on plan "
                   "and carried, so no criticized grade is warranted.",
    ),
}
NARRATIVE["case_03b"] = NARRATIVE["case_03"]
NARRATIVE["case_04"] = NARRATIVE["case_01"]  # never reached: Pass 0 stops this case first
CLASSIFY["case_03b"] = CLASSIFY["case_03"]


def _llm(case_id, extract=None, classify=None):
    return FakeLLM({
        ClassifyOut: classify or CLASSIFY[case_id],
        ExtractOut: extract or (lambda _user: ground_truth_extract(case_id)),
        NarrativeOut: NARRATIVE[case_id],
        CriticOut: CriticOut(notes=[]),
    })


@pytest.fixture
def make_runner(tmp_path):
    def build(llm, db="checkpoints.sqlite"):
        return ReviewRunner(llm, checkpoint_path=tmp_path / db, runs_dir=tmp_path / "runs")
    return build


def _gate(payload, gid):
    return next(g for g in payload["gates"] if g["id"] == gid)


def test_case_04_is_blocked_before_any_llm_call(make_runner):
    llm = _llm("case_04")
    result = make_runner(llm).start("case_04", SYNTH / "case_04")
    assert result["status"] == "BLOCKED"
    assert result["paused"] is False
    assert llm.calls == []  # Pass 0 stops the run before classify, extract or narrate


def test_case_02_pauses_for_human_review(make_runner):
    result = make_runner(_llm("case_02")).start("case_02", SYNTH / "case_02")
    assert result["paused"] is True
    payload = result["payload"]
    assert payload["kind"] == "human_review"
    assert payload["tier"] == "RED"
    assert payload["proposed_grade"] == "6-Special Mention"
    assert payload["open_gates"] == 0
    assert payload["citations"]["commitment"]["doc"] == "Loan Presentation"


def test_approved_review_is_final_and_writes_run_record(make_runner, tmp_path):
    runner = make_runner(_llm("case_01"))
    runner.start("case_01", SYNTH / "case_01")
    result = runner.resume("case_01", {"reviewer": "A. Reviewer", "approve": True})
    assert result == {"status": "FINAL", "paused": False, "payload": None}
    record = json.loads((tmp_path / "runs" / "case_01" / "review.json").read_text(encoding="utf-8"))
    assert record["status"] == "FINAL"
    assert record["results"]["tier"] == "GREEN"
    audit = json.loads((tmp_path / "runs" / "case_01" / "audit.json").read_text(encoding="utf-8"))
    assert {"intake", "pass0", "classify", "extract", "verify", "compute", "narrate", "critic",
            "human_review", "export"} <= {entry["node"] for entry in audit}


def test_rejected_review_stays_draft(make_runner):
    runner = make_runner(_llm("case_02"))
    runner.start("case_02", SYNTH / "case_02")
    assert runner.resume("case_02", {"reviewer": "A. Reviewer", "approve": False})["status"] == "DRAFT"


def test_escalation_pauses_then_resumes_with_reviewer_selector(make_runner):
    classify = ClassifyOut(property_type="retail_anchored", collateral_type="improved_property",
                           stage="stabilized", guaranty_is_partial_or_limited=None)
    runner = make_runner(_llm("case_02", classify=classify))
    first = runner.start("case_02", SYNTH / "case_02")
    assert first["paused"] and first["payload"]["kind"] == "escalate"
    assert any(item["item"] == "Recourse selector" for item in first["payload"]["open_items"])

    second = runner.resume("case_02", {"recourse": "non_recourse"})
    assert second["paused"] and second["payload"]["kind"] == "human_review"
    snapshot = runner.snapshot("case_02")
    assert snapshot.selectors.recourse.value == "non_recourse"
    assert any(c.status == "DECIDED_BY_REVIEWER" for c in snapshot.judgement_calls)


def test_extraction_retry_repairs_a_failed_citation(make_runner):
    bad = ground_truth_extract("case_01", mutate=lambda f: f.update(
        commitment=CitedValue(value=18000, doc="Loan Presentation", page=1, quote="Commitment: 1")))
    answers = iter([bad, ground_truth_extract("case_01")])
    runner = make_runner(_llm("case_01", extract=lambda _user: next(answers)))
    result = runner.start("case_01", SYNTH / "case_01")
    assert result["paused"] and result["payload"]["kind"] == "human_review"
    state = runner.snapshot("case_01")
    assert state.extract_attempts == 2
    assert state.citation_failures == []


def test_persistent_citation_failure_blocks_final(make_runner):
    bad = ground_truth_extract("case_01", mutate=lambda f: f.update(
        commitment=CitedValue(value=18000, doc="Loan Presentation", page=1, quote="Commitment: 1")))
    runner = make_runner(_llm("case_01", extract=lambda _user: bad))
    result = runner.start("case_01", SYNTH / "case_01")
    assert _gate(result["payload"], "G-CIT")["status"] == "FIX"
    assert runner.snapshot("case_01").extract_attempts == 3  # first attempt plus two retries
    final = runner.resume("case_01", {"reviewer": "A. Reviewer", "approve": True})
    assert final["status"] == "DRAFT"  # approval cannot override an open gate


def test_grade_change_recomputes_and_redrafts_before_approval(make_runner):
    runner = make_runner(_llm("case_03"))
    first = runner.start("case_03", SYNTH / "case_03")
    assert first["payload"]["proposed_grade"] == "6-Special Mention"
    assert _gate(first["payload"], "G-GRADE")["status"] == "FIX"  # draft narrative says 4W, grade in use is 6-SM

    second = runner.resume("case_03", {"reviewer": "A. Reviewer", "grade": "4W-Acceptable/Weak", "approve": False})
    assert second["paused"] and second["payload"]["kind"] == "human_review"
    assert second["payload"]["grade_in_use"] == "4W-Acceptable/Weak"
    assert second["payload"]["open_gates"] == 0

    final = runner.resume("case_03", {"approve": True})  # no grade restated: keeps the reviewer's grade
    assert final["status"] == "FINAL"


def test_paused_review_survives_a_restart(make_runner, tmp_path):
    db = "shared.sqlite"
    make_runner(_llm("case_02"), db=db).start("case_02", SYNTH / "case_02")
    restarted = make_runner(_llm("case_02"), db=db)  # new graph and connection, same checkpoint file
    result = restarted.resume("case_02", {"reviewer": "A. Reviewer", "approve": True})
    assert result["status"] == "FINAL"
