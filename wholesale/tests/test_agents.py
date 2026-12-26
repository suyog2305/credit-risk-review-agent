"""Phase 3 agent tests with a fake LLM. No network calls.

The fake returns the ground truth, or a deliberately wrong answer, so these tests check the
deterministic code around the model: the verifier, the retry loop, the recourse rule,
the narrative gates and the client-facing facts.
"""

import json

import pytest

from creditlens.agents.citations import coerce, stage_from_facts, verify_field
from creditlens.agents.classify import classify, recourse_from_guaranty
from creditlens.agents.critic import llm_critic, narrative_gates
from creditlens.agents.extract import extract_verified
from creditlens.agents.llm import make_client
from creditlens.agents.narrate import client_facts, narrate
from creditlens.agents.schemas import ClassifyOut, CitedValue, CriticOut, NarrativeOut
from creditlens.models import CollateralType, PropertyType, Recourse, Stage
from creditlens.rules import compute
from tests.fakes import FakeLLM, ground_truth_extract, load_pages
from tests.golden_fixtures import CASE_01, CASE_02, CASE_03, CASE_03B


# ----- verifier -----

def test_verifier_accepts_exact_ground_truth_for_case_01():
    result = extract_verified(_client(ground_truth_extract("case_01")), load_pages("case_01"))
    assert result.citation_failures == []
    assert result.attempts == 1
    assert result.facts.commitment.value == 18000
    assert result.facts.nonaccrual.value is False
    assert result.facts.bank_grade.value == "4-Acceptable"


def _client(extract_out, **extra):
    from creditlens.agents.schemas import ExtractOut
    answers = {ExtractOut: extract_out}
    answers.update(extra)
    return FakeLLM(answers)


def test_quote_not_on_cited_page_is_rejected():
    out = ground_truth_extract("case_01", mutate=lambda f: f.update(
        commitment=CitedValue(value=18000, doc="Loan Presentation", page=1, quote="Commitment: 99,999")))
    result = extract_verified(_client(out), load_pages("case_01"), max_retries=0)
    assert "commitment" in result.citation_failures
    assert result.facts.commitment.value is None
    assert result.facts.commitment.reason_if_missing == "citation not verified"


def test_figure_must_appear_in_its_quote():
    pages = load_pages("case_01")
    cited = CitedValue(value=18000, doc="Loan Presentation", page=1, quote="Outstanding: 17,400")
    assert verify_field("commitment", cited, pages) == "figure not in quote"


def test_flag_must_match_its_quote():
    pages = load_pages("case_01")
    cited = CitedValue(value=True, doc="Loan Presentation", page=1, quote="Nonaccrual: No")
    assert verify_field("nonaccrual", cited, pages) == "flag not in quote"


@pytest.mark.parametrize("cited, reason", [
    (CitedValue(value=1, doc="Nope", page=1, quote="x"), "unknown document"),
    (CitedValue(value=1, doc="Loan Presentation", page=9, quote="Borrower"), "page out of range"),
    (CitedValue(value=1, doc="Loan Presentation", page=1, quote=None), "no quote"),
])
def test_structural_citation_failures(cited, reason):
    assert verify_field("commitment", cited, load_pages("case_01")) == reason


def test_retry_repairs_a_failed_field_within_the_limit():
    good = ground_truth_extract("case_01")
    bad = ground_truth_extract("case_01", mutate=lambda f: f.update(
        commitment=CitedValue(value=18000, doc="Loan Presentation", page=1, quote="Commitment: 1")))
    responses = iter([bad, good])

    class TwoStep(FakeLLM):
        def structured(self, schema, system, user):
            return next(responses)

    result = extract_verified(TwoStep({}), load_pages("case_01"))
    assert result.attempts == 2
    assert result.citation_failures == []
    assert result.facts.commitment.value == 18000


def test_persistent_failure_stops_after_two_retries():
    bad = ground_truth_extract("case_01", mutate=lambda f: f.update(
        commitment=CitedValue(value=18000, doc="Loan Presentation", page=1, quote="Commitment: 1")))
    result = extract_verified(_client(bad), load_pages("case_01"))
    assert result.attempts == 3  # first attempt plus two retries
    assert result.citation_failures == ["commitment"]


def test_unverified_citation_feeds_gate_g_cit():
    facts = extract_verified(_client(ground_truth_extract("case_01")), load_pages("case_01")).facts
    results = compute(facts, CASE_01["selectors"], CASE_01["stage"], CASE_01["reviewer_grade"],
                      citation_failures=["commitment"])
    assert {g.id: g.status for g in results.gates}["G-CIT"] == "FIX"


def test_coerce_reads_numbers_flags_and_text():
    assert coerce("commitment", "18,000") == 18000
    assert coerce("nonaccrual", "No") is False
    assert coerce("nonaccrual", "maybe") is None
    assert coerce("commitment", "n/a") is None
    assert coerce("bank_grade", " 4-Acceptable ") == "4-Acceptable"


# ----- stage derivation -----

def test_stage_is_derived_from_cited_facts():
    facts = extract_verified(_client(ground_truth_extract("case_03")), load_pages("case_03")).facts
    stage = stage_from_facts(facts, Stage.LEASE_UP)
    assert (stage.on_plan, stage.carried, stage.stabilized_dscr) == (True, True, 1.25)
    facts_b = extract_verified(_client(ground_truth_extract("case_03b")), load_pages("case_03b")).facts
    assert stage_from_facts(facts_b, Stage.LEASE_UP).carried is False


# ----- classify and recourse rule -----

@pytest.mark.parametrize("partial, covers, expected", [
    (False, None, Recourse.RECOURSE),
    (True, True, Recourse.RECOURSE),
    (True, False, Recourse.NON_RECOURSE),
    (None, None, None),
    (True, None, None),
])
def test_recourse_rule(partial, covers, expected):
    selector, call = recourse_from_guaranty(partial, covers)
    assert selector == expected
    assert call.status == ("OPEN_ESCALATE" if expected is None else "DECIDED_BY_RULE")


def test_classify_applies_rule_to_a_limited_guaranty_and_flags_open_questions():
    answer = ClassifyOut(property_type="retail_anchored", collateral_type="improved_property",
                         stage="stabilized", guaranty_is_partial_or_limited=True,
                         guaranty_covers_full_exposure=False,
                         proposed_judgement_calls=["Is the appraisal stale?"])
    result = classify(FakeLLM({ClassifyOut: answer}), load_pages("case_02"))
    assert result.selectors.recourse == Recourse.NON_RECOURSE
    assert result.selectors.property_type == PropertyType.RETAIL_ANCHORED
    assert result.selectors.collateral_type == CollateralType.IMPROVED_PROPERTY
    assert result.stage == Stage.STABILIZED
    statuses = [c.status for c in result.judgement_calls]
    assert statuses.count("DECIDED_BY_RULE") == 1
    assert "Is the appraisal stale?" in [c.decision for c in result.judgement_calls]


def test_unknown_property_type_is_escalated_not_guessed():
    answer = ClassifyOut(property_type=None, guaranty_is_partial_or_limited=False)
    result = classify(FakeLLM({ClassifyOut: answer}), load_pages("case_01"))
    assert result.selectors.property_type is None
    assert any(c.item == "Property type" and c.status == "OPEN_ESCALATE" for c in result.judgement_calls)


# ----- narrative -----

def _results(case):
    return compute(case["facts"], case["selectors"], case["stage"], case["reviewer_grade"])


def test_client_facts_leave_out_tier_rules_and_exception_codes():
    payload = client_facts(_results(CASE_02), CASE_02["selectors"], CASE_02["facts"])
    lowered = json.dumps(payload).lower()
    for banned in ['"tier"', "rule_number", '"ex-', '"red"', "rubric"]:
        assert banned not in lowered, banned
    assert payload["rating_action_notches"] == 3
    assert payload["dscr_basis"] == "trailing basis"
    assert payload["amounts_000"]["commitment"] == 30000


CLEAN_CASE_02 = NarrativeOut(
    overview="Harbor Point Retail LP is a retail - anchored facility with a 30,000 commitment, fully outstanding.",
    financial_performance="Trailing DSCR is 0.92x against a 1.30x minimum for a non-recourse retail loan.",
    collateral_guaranty="Loan-to-value is 66.7% against a 60% limit. Collateral coverage is 1.44x.",
    policy_exceptions="Three exceptions: loan-to-value above limit (medium), DSCR below minimum (high), amortization above maximum (medium).",
    rating_validation="Retail, anchored, non-recourse. Governing test is trailing DSCR, which is below the minimum.",
    conclusion="Risk grade: 6-Special Mention, a downgrade of 3 notches. Substandard is not supported because coverage and liquidity exceed minimums.",
).model_dump()


def _gates(narrative, case=CASE_02):
    results = _results(case)
    payload = client_facts(results, case["selectors"], case["facts"])
    return {g.id: g.status for g in narrative_gates(narrative, results, payload)}


def test_clean_narrative_passes_all_narrative_gates():
    statuses = _gates(CLEAN_CASE_02)
    assert set(statuses.values()) == {"OK"}, statuses


def test_concur_when_action_is_downgrade_fails_g_act():
    bad = {**CLEAN_CASE_02, "conclusion": "Risk grade: 6-Special Mention. We concur with the bank."}
    assert _gates(bad)["G-ACT"] == "FIX"


def test_invented_number_fails_g_num():
    bad = {**CLEAN_CASE_02, "overview": CLEAN_CASE_02["overview"] + " Total liens are 1,234."}
    assert _gates(bad)["G-NUM"] == "FIX"


def test_internal_vocabulary_and_dashes_fail_g_lang():
    assert _gates({**CLEAN_CASE_02, "overview": "The tier is RED."})["G-LANG"] == "FIX"
    assert _gates({**CLEAN_CASE_02, "overview": "Clean \u2014 dash."})["G-LANG"] == "FIX"


def test_empty_section_blocks_g_nar():
    assert _gates({**CLEAN_CASE_02, "policy_exceptions": "  "})["G-NAR"] == "BLOCK"


def test_grade_outside_conclusion_fails_g_grade():
    bad = {**CLEAN_CASE_02, "overview": CLEAN_CASE_02["overview"] + " Grade 6-Special Mention."}
    assert _gates(bad)["G-GRADE"] == "FIX"


def test_grade_missing_from_conclusion_fails_g_grade():
    bad = {**CLEAN_CASE_02, "conclusion": "A downgrade of 3 notches is recommended."}
    assert _gates(bad)["G-GRADE"] == "FIX"


def test_narrate_uses_client_facts_and_returns_six_sections():
    out = NarrativeOut(**CLEAN_CASE_02)
    client = FakeLLM({NarrativeOut: out})
    result = narrate(client, _results(CASE_02), CASE_02["selectors"], CASE_02["facts"])
    assert set(result.narrative) == {"overview", "financial_performance", "collateral_guaranty",
                                     "policy_exceptions", "rating_validation", "conclusion"}
    sent = client.calls[0][1]
    assert '"tier"' not in sent and '"EX-' not in sent


def test_llm_critic_returns_advisory_notes_only():
    client = FakeLLM({CriticOut: CriticOut(notes=["Overview contradicts conclusion."])})
    assert llm_critic(client, CLEAN_CASE_02) == ["Overview contradicts conclusion."]


# ----- configuration -----

def test_make_client_refuses_without_api_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        make_client()
