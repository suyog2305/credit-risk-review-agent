"""Live check against a real provider. Skipped unless a provider key is set.

Build-plan "done when" for Phase 3: case_01 extraction matches ground truth on the live model.
Run:  pytest -q tests/test_live_llm.py   (with ANTHROPIC_API_KEY or OPENAI_API_KEY set)
"""

import json
import os
from pathlib import Path

import pytest

from creditlens.agents.extract import extract_verified
from creditlens.agents.llm import make_client
from tests.fakes import load_pages
from tests.golden_fixtures import CASE_01

LIVE = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("OPENAI_API_KEY"))
TRUTH = Path(__file__).resolve().parents[1] / "data" / "synthetic" / "case_01" / "case.json"


@pytest.mark.skipif(not LIVE, reason="no provider API key set; live LLM check skipped")
def test_case_01_extraction_matches_ground_truth_live():
    client = make_client()
    result = extract_verified(client, load_pages("case_01"))
    truth = json.loads(TRUTH.read_text(encoding="utf-8"))["facts"]

    assert result.citation_failures == [], f"unverified citations: {result.citation_failures}"
    mismatches = []
    for name, fact in truth.items():
        got = getattr(result.facts, name).value
        expected = fact["value"]
        ok = (abs(got - expected) < 1e-6) if isinstance(expected, (int, float)) and not isinstance(expected, bool) \
            else got == expected
        if not ok:
            mismatches.append(f"{name}: got {got!r}, expected {expected!r}")
    assert not mismatches, "\n".join(mismatches)
