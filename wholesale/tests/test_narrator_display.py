"""The narrator sees display text only: no raw decimals, no codes, no field names.

The number gate still checks against the numeric payload, so these tests also confirm that
every displayed figure rounds from a real value.
"""

import json
import re

import pytest

from creditlens.agents.critic import NUMBER, _allowed_forms, _number_ok
from creditlens.agents.narrate import client_facts, display_value, narrator_facts
from tests.test_agents import CASE_01, CASE_02, _results

RAW_DECIMAL = re.compile(r"\d\.\d{4,}")          # e.g. 0.14444444444444443
CODES = re.compile(r"\b(PASS|MONITOR|EXCEPTION|N/A)\b")
FIELD_NAMES = re.compile(r"\b[a-z]+_[a-z_]+\b")  # e.g. rating_action_notches


def _values_text(obj) -> str:
    """Only the strings and numbers the narrator reads as values. JSON keys are scaffolding and are skipped."""
    if isinstance(obj, dict):
        return " ".join(_values_text(v) for v in obj.values())
    if isinstance(obj, list):
        return " ".join(_values_text(v) for v in obj)
    return "" if obj is None else str(obj)


@pytest.mark.parametrize("case", [CASE_01, CASE_02])
def test_display_values_have_no_raw_decimals_codes_or_field_names(case):
    text = _values_text(narrator_facts(_results(case), case["selectors"], case["facts"]))
    assert not RAW_DECIMAL.search(text)
    assert not CODES.search(text)
    assert not FIELD_NAMES.search(text)


def test_ratios_are_formatted_for_print():
    payload = narrator_facts(_results(CASE_01), CASE_01["selectors"], CASE_01["facts"])
    assert payload["ratios"]["debt_yield"] == "14.4%"
    assert payload["ratios"]["governing_dscr"] == "1.41x"
    assert payload["amounts"]["commitment"] == "$18,000 thousand"


def test_outcomes_are_plain_words():
    payload = narrator_facts(_results(CASE_02), CASE_02["selectors"], CASE_02["facts"])
    outcomes = {row["test"]: row["outcome"] for row in payload["tests"]}
    assert outcomes["debt service coverage against the minimum"] in {
        "meets the limit", "is outside the limit", "is flagged for monitoring"}
    assert all(word not in value for value in outcomes.values() for word in ("PASS", "MONITOR", "EXCEPTION"))


def test_every_displayed_number_traces_to_the_numeric_payload():
    results = _results(CASE_01)
    display = narrator_facts(results, CASE_01["selectors"], CASE_01["facts"])
    numeric = client_facts(results, CASE_01["selectors"], CASE_01["facts"])
    allowed = _allowed_forms(numeric)
    for text in [json.dumps(display)]:
        for token in NUMBER.findall(text):
            value = float(token.replace(",", ""))
            if value in (1, 2, 3, 4, 5, 6, 7, 8, 9, 0):  # digits inside words such as "1-4" or "2 years"
                continue
            assert _number_ok(value, allowed), f"displayed {token} does not trace to a fact"


@pytest.mark.parametrize("kind, value, expected", [
    ("pct", 0.144444, "14.4%"),
    ("x", 1.405405, "1.41x"),
    ("years", 10.0, "10 years"),
    ("money", 18000.0, "$18,000 thousand"),
])
def test_display_value_formats(kind, value, expected):
    assert display_value(kind, value) == expected
