"""Phase 7 harness tests. These use the fake LLM replaying ground truth, so they test the scoring
and plumbing, not any model's accuracy. Live numbers come from the CLI with real keys."""

import json
from pathlib import Path

import pytest

from creditlens.agents.schemas import ExtractOut
from creditlens.eval.model_compare import (
    RunScore,
    render_markdown,
    run_case,
    score_state,
    values_match,
)
from creditlens.models import ReviewState
from tests.fakes import ground_truth_extract
from tests.test_graph import _llm

SYNTH = Path(__file__).resolve().parents[1] / "data" / "synthetic"


def _truth(case_id):
    return json.loads((SYNTH / case_id / "case.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("got, truth, expected", [
    (18000, 18000, True),
    (17999.99, 18000, True),           # within 0.5%
    (17000, 18000, False),
    ("Hotel", "hotel", True),           # case-insensitive text
    (True, True, True),
    (False, True, False),
    (None, None, True),
    (None, 5, False),
    (5, None, False),
])
def test_values_match(got, truth, expected):
    assert values_match(got, truth) is expected


@pytest.mark.parametrize("case_id", ["case_01", "case_02", "case_03", "case_03b"])
def test_perfect_extraction_scores_full_marks(case_id, tmp_path):
    score = run_case("fake:perfect", _llm(case_id), case_id, tmp_path)
    assert score.extraction_accuracy == 1.0
    assert score.citation_pass_rate == 1.0
    assert score.notes == []


def test_case_04_blocked_has_no_extraction_score(tmp_path):
    score = run_case("fake:perfect", _llm("case_04"), "case_04", tmp_path)
    assert score.status == "BLOCKED"
    assert score.extraction_accuracy is None
    assert score.citation_pass_rate is None
    assert score.grade_match is None


def test_wrong_value_lowers_accuracy_and_is_named(tmp_path):
    def mutate(f):
        f["commitment"] = {"value": 1, "doc": "Loan Presentation", "page": 1,
                           "quote": "Commitment: 30,000", "reason_if_missing": None}
    bad = ground_truth_extract("case_02", mutate=mutate)
    score = run_case("fake:wrong", _llm("case_02", extract=lambda _u: bad), "case_02", tmp_path)
    assert score.extraction_accuracy < 1.0
    assert any(note.startswith("commitment") for note in score.notes)


def test_grade_match_compares_draft_grade_to_golden(tmp_path):
    score = run_case("fake:perfect", _llm("case_02"), "case_02", tmp_path)
    assert score.grade == "6-Special Mention"
    assert score.grade_match is True


def test_render_markdown_has_row_per_case_and_model_total():
    scores = [
        RunScore(model="m1", case_id="case_01", status="FINAL", extraction_correct=15, extraction_total=15,
                 answered=15, citation_failures=0, grade="6-Special Mention",
                 expected_grade="6-Special Mention", rule_determined=True),
        RunScore(model="m1", case_id="case_03", status="DRAFT", extraction_correct=18, extraction_total=18,
                 answered=18, grade="6-Special Mention", expected_grade="4W-Acceptable/Weak"),
        RunScore(model="m1", case_id="case_04", status="BLOCKED", notes=["blocked"]),
    ]
    table = render_markdown(scores)
    assert "| m1 | case_01 | FINAL | 15/15 (100%) | 100% | yes |" in table
    assert "no (6-Special Mention vs 4W-Acceptable/Weak) [pass range: reviewer sets grade]" in table
    assert "| m1 | case_04 | BLOCKED | 0/0 (n/a) | n/a | n/a |" in table
    assert "**m1 total**" in table
    assert "1/2 draft; rule-set grades 1/1" in table


def test_score_state_counts_failed_citations_against_pass_rate():
    state = ReviewState(case_id="case_01", status="DRAFT", citation_failures=["commitment"],
                        raw_extract=ground_truth_extract("case_01").model_dump())
    score = score_state("m", "case_01", state, _truth("case_01"))
    assert score.answered == len(_truth("case_01")["facts"])
    assert score.citation_pass_rate == pytest.approx(1 - 1 / score.answered)
