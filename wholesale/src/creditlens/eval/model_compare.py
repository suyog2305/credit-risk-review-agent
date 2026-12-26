"""Model-agnostic comparison (build-plan Phase 7).

Runs every synthetic case through the real graph once per model, answers the pauses
automatically from the ground truth, and scores each run against case.json:

  extraction accuracy   share of ground-truth facts the model extracted with the right value
  citation pass rate    share of answered facts whose citation survived verification
  grade match           draft grade the graph produced equals the golden reviewer grade
  status                FINAL / DRAFT / BLOCKED as the graph ended

Automatic answers are not a human review. They approve the draft grade, so the grade column
measures what the rules and model produced before any reviewer change.

CLI:
  python -m creditlens.eval.model_compare --model anthropic:claude-sonnet-5-5 --model openai:<model-id>
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from creditlens.agents.llm import ChatModelClient
from creditlens.graph import ReviewRunner
from creditlens.rules.rubric import PASS_LABEL

ROOT = Path(__file__).resolve().parents[3]
SYNTHETIC_DIR = ROOT / "data" / "synthetic"
EVAL_DIR = ROOT / "data" / "eval"
CASES = ["case_01", "case_02", "case_03", "case_03b", "case_04"]


@dataclass
class RunScore:
    model: str
    case_id: str
    status: str
    extraction_correct: int = 0
    extraction_total: int = 0
    answered: int = 0
    citation_failures: int = 0
    grade: str | None = None
    expected_grade: str | None = None
    rule_determined: bool = False   # True when a rubric row set the grade; False for a pass range
    notes: list[str] = field(default_factory=list)

    @property
    def extraction_accuracy(self) -> float | None:
        return self.extraction_correct / self.extraction_total if self.extraction_total else None

    @property
    def citation_pass_rate(self) -> float | None:
        if not self.answered:
            return None
        return (self.answered - self.citation_failures) / self.answered

    @property
    def grade_match(self) -> bool | None:
        if self.expected_grade is None:
            return None
        return self.grade == self.expected_grade


def values_match(got, truth) -> bool:
    """Numbers within 0.5% (rounding in the source), strings case-insensitive, flags exact, None only for None."""
    if truth is None:
        return got is None
    if got is None:
        return False
    if isinstance(truth, bool) or isinstance(got, bool):
        return bool(got) == bool(truth)
    if isinstance(truth, (int, float)):
        try:
            return math.isclose(float(got), float(truth), rel_tol=0.005, abs_tol=0.01)
        except (TypeError, ValueError):
            return False
    return str(got).strip().lower() == str(truth).strip().lower()


def score_state(model: str, case_id: str, state, truth: dict) -> RunScore:
    """Score the final graph state against the ground truth for one case."""
    score = RunScore(model=model, case_id=case_id, status=state.status,
                     expected_grade=truth.get("reviewer_grade"))
    if state.results is not None:
        score.grade = state.results.reviewer_grade or state.proposed_grade
        baseline = state.results.rubric.baseline_label
        # A pass range ("1-4 Pass") spans eight grades. The rules do not choose one, so the grade
        # is a reviewer call, and a difference from the golden grade is not a model error.
        score.rule_determined = baseline not in (None, PASS_LABEL)
    if state.status == "BLOCKED":
        score.notes.append("no extraction (blocked before the model ran)")
        return score

    # A run that never produced facts scores zero on extraction, not "no data": missing output counts against the model.
    truth_facts = truth["facts"]
    score.extraction_total = len(truth_facts)
    for name, expected in truth_facts.items():
        got = getattr(state.facts, name, None) if state.facts is not None else None
        got_value = got.value if got is not None else None
        if values_match(got_value, expected["value"]):
            score.extraction_correct += 1
        else:
            score.notes.append(f"{name}: got {got_value!r}, expected {expected['value']!r}")

    raw = state.raw_extract or {}
    score.answered = sum(1 for v in raw.values() if isinstance(v, dict) and v.get("value") is not None)
    score.citation_failures = len(state.citation_failures)
    return score


def _auto_decision(payload: dict, truth: dict) -> dict:
    """Answer a pause from ground truth. Escalations get the golden selectors; reviews approve the draft."""
    if payload["kind"] == "escalate":
        selectors = truth["selectors"]
        decision = {key: selectors[key] for key in ("property_type", "recourse", "collateral_type") if key in selectors}
        if truth["stage"].get("stage"):
            decision["stage"] = truth["stage"]["stage"]
        decision["acknowledge_model_questions"] = True
        return decision
    return {"reviewer": "automated check", "approve": True}


def run_case(model_label: str, client, case_id: str, work_dir: Path) -> RunScore:
    truth = json.loads((SYNTHETIC_DIR / case_id / "case.json").read_text(encoding="utf-8"))
    case_work = work_dir / model_label.replace(":", "_").replace("/", "_") / case_id
    if case_work.exists():
        shutil.rmtree(case_work)
    runner = ReviewRunner(client, checkpoint_path=case_work / "checkpoints.sqlite", runs_dir=case_work / "runs")
    thread = case_id
    result = runner.start(case_id, SYNTHETIC_DIR / case_id, thread)
    for _ in range(10):  # more than enough for the graph's pauses; a loop here would be a bug
        if not result["paused"]:
            break
        result = runner.resume(thread, _auto_decision(result["payload"], truth))
    state = runner.snapshot(thread)
    return score_state(model_label, case_id, state, truth)


def run_matrix(clients: dict[str, object], cases: list[str] = CASES, work_dir: Path = EVAL_DIR / "work") -> list[RunScore]:
    return [run_case(label, client, case_id, work_dir) for label, client in clients.items() for case_id in cases]


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0%}"


def render_markdown(scores: list[RunScore]) -> str:
    lines = [
        "| Model | Case | Status | Extraction accuracy | Citation pass rate | Grade match (draft vs golden) |",
        "|---|---|---|---|---|---|",
    ]
    for s in scores:
        if s.grade_match is None:
            grade = "n/a"
        elif s.grade_match:
            grade = "yes"
        else:
            grade = f"no ({s.grade} vs {s.expected_grade})"
        if s.grade_match is not None and not s.rule_determined:
            grade += " [pass range: reviewer sets grade]"
        lines.append(f"| {s.model} | {s.case_id} | {s.status} | {s.extraction_correct}/{s.extraction_total} "
                     f"({_pct(s.extraction_accuracy)}) | {_pct(s.citation_pass_rate)} | {grade} |")
    for model in dict.fromkeys(s.model for s in scores):
        rows = [s for s in scores if s.model == model]
        ext = sum(s.extraction_correct for s in rows), sum(s.extraction_total for s in rows)
        cit = sum(s.answered - s.citation_failures for s in rows), sum(s.answered for s in rows)
        graded = [s for s in rows if s.grade_match is not None]
        matched = sum(1 for s in graded if s.grade_match)
        determined = [s for s in graded if s.rule_determined]
        determined_matched = sum(1 for s in determined if s.grade_match)
        lines.append(f"| **{model} total** | all | | {ext[0]}/{ext[1]} ({_pct(ext[0] / ext[1] if ext[1] else None)}) "
                     f"| {_pct(cit[0] / cit[1] if cit[1] else None)} | {matched}/{len(graded)} draft; "
                     f"rule-set grades {determined_matched}/{len(determined)} |")
    return "\n".join(lines)


def _parse_model(spec: str) -> tuple[str, ChatModelClient]:
    provider, _, model = spec.partition(":")
    if not provider or not model:
        raise SystemExit(f"--model needs provider:model-id, got {spec!r}")
    return spec, ChatModelClient(provider=provider, model=model)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare models on all synthetic cases.")
    parser.add_argument("--model", action="append", required=True, help="provider:model-id (repeat for each model)")
    parser.add_argument("--out", type=Path, default=EVAL_DIR / "model_compare.md")
    args = parser.parse_args(argv)

    clients = dict(_parse_model(spec) for spec in args.model)
    scores = run_matrix(clients)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    table = render_markdown(scores)
    args.out.write_text(table + "\n", encoding="utf-8")
    args.out.with_suffix(".json").write_text(json.dumps([s.__dict__ | {
        "extraction_accuracy": s.extraction_accuracy, "citation_pass_rate": s.citation_pass_rate,
        "grade_match": s.grade_match} for s in scores], indent=2, default=str), encoding="utf-8")
    print(table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
