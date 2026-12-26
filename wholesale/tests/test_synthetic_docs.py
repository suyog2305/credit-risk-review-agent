"""Phase 2 acceptance: the synthetic PDFs open, every ground-truth figure is findable on its
cited page, the fact values match the golden fixtures, and Pass 0 behaves correctly.
"""

import importlib.util
import json
import re
from pathlib import Path

import pytest
from reportlab.pdfgen import canvas

from creditlens.docs.doc_names import DOC_FILES
from creditlens.docs.loader import legibility, load_case, load_document, pass0
from tests.golden_fixtures import CASE_01, CASE_02, CASE_03, CASE_03B, CASE_04

ROOT = Path(__file__).resolve().parents[1]
COMMITTED = ROOT / "data" / "synthetic"
GOLDEN = {"case_01": CASE_01, "case_02": CASE_02, "case_03": CASE_03, "case_03b": CASE_03B, "case_04": CASE_04}


def _load_generator():
    spec = importlib.util.spec_from_file_location("make_synthetic_docs", ROOT / "scripts" / "make_synthetic_docs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gen = _load_generator()


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("synthetic")
    gen.build_all(out)
    return out


def test_committed_data_matches_generator(built):
    for case_id in GOLDEN:
        committed = json.loads((COMMITTED / case_id / "case.json").read_text(encoding="utf-8"))
        fresh = json.loads((built / case_id / "case.json").read_text(encoding="utf-8"))
        assert committed == fresh, f"{case_id}: rerun scripts/make_synthetic_docs.py"


@pytest.mark.parametrize("case_id", list(GOLDEN))
def test_every_ground_truth_figure_is_findable_on_its_cited_page(built, case_id):
    truth = json.loads((built / case_id / "case.json").read_text(encoding="utf-8"))
    for key, fact in truth["facts"].items():
        rec = load_document(built / case_id / DOC_FILES[fact["doc"]], fact["doc"])
        assert rec.status == "LOADED", f"{case_id} {key}: {fact['doc']} did not load"
        assert fact["page"] <= len(rec.pages), f"{case_id} {key}: cited page missing"
        page_text = _norm(rec.pages[fact["page"] - 1])
        assert _norm(fact["quote"]) in page_text, f"{case_id} {key}: quote not on page: {fact['quote']!r}"


@pytest.mark.parametrize("case_id", list(GOLDEN))
def test_fact_values_match_golden_fixtures(built, case_id):
    truth = json.loads((built / case_id / "case.json").read_text(encoding="utf-8"))
    golden_facts = GOLDEN[case_id]["facts"]
    golden_stage = GOLDEN[case_id]["stage"]
    for field in type(golden_facts).model_fields:
        expected = getattr(golden_facts, field).value
        if field == "interest_reserve_months":
            # Carried is derived in code from the reserve months, so compare the derivation
            if field in truth["facts"]:
                assert (truth["facts"][field]["value"] >= 12) == golden_stage.carried, f"{case_id} carried"
            continue
        if field in ("on_plan", "stabilized_dscr"):
            expected = getattr(golden_stage, field)
        if field in truth["facts"]:
            actual = truth["facts"][field]["value"]
            assert actual == pytest.approx(expected) if isinstance(expected, float) else actual == expected, \
                f"{case_id} {field}: {actual} != {expected}"
        else:
            assert expected is None, f"{case_id} {field}: golden has {expected} but document does not state it"


def test_all_provided_documents_are_legible(built):
    for case_id in GOLDEN:
        records = load_case(built / case_id)
        for rec in records.values():
            if rec.status == "LOADED":
                assert rec.legible, f"{case_id} {rec.doc}: {rec.reason}"


def test_case_01_to_03b_pass_pass0(built):
    for case_id in ["case_01", "case_02", "case_03", "case_03b"]:
        result = pass0(load_case(built / case_id))
        assert not result.blocked, f"{case_id}: {result.blocking}"


def test_case_04_is_blocked_by_missing_operating_statement(built):
    result = pass0(load_case(built / "case_04"))
    assert result.blocked
    assert any("Operating Statement (T-12)" in msg and "not provided" in msg for msg in result.blocking)


def test_missing_supporting_document_does_not_block(tmp_path):
    gen.build_all(tmp_path)
    (tmp_path / "case_01" / DOC_FILES["Rent Roll (summary)"]).unlink()
    result = pass0(load_case(tmp_path / "case_01"))
    assert not result.blocked


def test_scanned_page_has_no_text_layer(tmp_path):
    path = tmp_path / "scanned.pdf"
    c = canvas.Canvas(str(path))
    c.rect(72, 600, 400, 200, fill=1)  # ink only, no text
    c.save()
    rec = load_document(path, "Loan Presentation")
    assert rec.status == "LOADED" and not rec.legible
    assert "no usable text layer" in rec.reason


def test_garbled_text_layer_is_illegible(tmp_path):
    path = tmp_path / "garbled.pdf"
    c = canvas.Canvas(str(path))
    c.setFont("Helvetica", 11)
    c.drawString(72, 700, "\u00a4\u00a7\u00b6\u00c3\u00b1\u00c3\u00b6\u00ff\u00fe\u00a4\u00a7\u00b6\u00c3\u00b1\u00c3\u00b6\u00ff\u00fe\u00a4\u00a7\u00b6")
    c.save()
    rec = load_document(path, "Promissory Note")
    assert not rec.legible and rec.reason == "garbled text layer"


def test_garbled_operating_statement_blocks_pass0(built, tmp_path):
    gen.build_all(tmp_path)
    bad = tmp_path / "case_01" / DOC_FILES["Operating Statement (T-12)"]
    c = canvas.Canvas(str(bad))
    c.setFont("Helvetica", 11)
    c.drawString(72, 700, "\u00a4\u00a7\u00b6\u00c3\u00b1\u00c3\u00b6\u00ff\u00fe\u00a4\u00a7\u00b6\u00c3\u00b1\u00c3\u00b6\u00ff\u00fe")
    c.save()
    result = pass0(load_case(tmp_path / "case_01"))
    assert result.blocked and any("Operating Statement" in msg for msg in result.blocking)


def test_legibility_accepts_clean_text():
    ok, reason = legibility(["Commitment: 18,000\nOutstanding: 17,400 and more words here"])
    assert ok and reason == ""
