"""LangGraph wiring (architecture sections 1 and 4).

Flow:
  intake -> pass0 --blocked--> END
  pass0 -> classify --open questions--> escalate (interrupt) --still open--> escalate
  classify -> extract -> verify --failures and attempts left--> extract (bounded retry)
  verify -> compute -> narrate -> critic -> human_review (interrupt)
  human_review --reviewer changed the grade--> compute (recompute and redraft)
  human_review -> export -> END   (FINAL only if all gates are OK and the reviewer approved)

Checkpointing: SQLite, keyed by thread_id. A paused review survives a restart and resumes
with Command(resume=...).

Run:  python -m creditlens.graph --case case_02
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from creditlens.agents.audit import audit_entry, node_audit
from creditlens.agents.citations import assemble, check_fields, stage_from_facts
from creditlens.agents.classify import classify
from creditlens.agents.critic import llm_critic, narrative_gates
from creditlens.agents.extract import MAX_RETRIES, extract_once, render_documents
from creditlens.agents.narrate import client_facts, narrate
from creditlens.agents.schemas import ExtractOut
from creditlens.docs.loader import access_log, load_case, pass0_from_log
from creditlens.export.linesheet import build_linesheet
from creditlens.models import (
    CollateralType,
    ExtractedField,
    JudgementCall,
    PropertyType,
    Recourse,
    ReviewerDecision,
    ReviewState,
    Selectors,
    Stage,
    StageInputs,
)
from creditlens.rules import compute
from creditlens.rules.rubric import PASS_LABEL

ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = ROOT / "data" / "runs"
SYNTHETIC_DIR = ROOT / "data" / "synthetic"
MAX_ATTEMPTS = MAX_RETRIES + 1  # first attempt plus retries
CHECKPOINT_TYPES = [
    "PropertyType", "Recourse", "CollateralType", "Selectors", "Stage", "StageInputs", "JudgementCall",
    "ExtractedField", "LoanFacts", "RulesResults", "Citation", "Ratios", "SectionTest", "Finding",
    "RubricResult", "GateResult", "ReviewerDecision",
]


def propose_grade(rubric, bank_grade: str | None) -> str | None:
    """Draft grade for the reviewer to confirm. A specific rubric grade wins; a pass range defers to the bank grade."""
    if rubric.baseline_label and rubric.baseline_label != PASS_LABEL:
        return rubric.baseline_label
    return bank_grade


def route_pass0(state: ReviewState) -> str:
    return "blocked" if state.status == "BLOCKED" else "ok"


def route_classify(state: ReviewState) -> str:
    return "escalate" if any(c.status == "OPEN_ESCALATE" for c in state.judgement_calls) else "extract"


def route_after_escalate(state: ReviewState) -> str:
    return "escalate" if any(c.status == "OPEN_ESCALATE" for c in state.judgement_calls) else "extract"


def route_verify(state: ReviewState) -> str:
    return "extract" if state.pending and state.extract_attempts < MAX_ATTEMPTS else "compute"


def route_human(state: ReviewState) -> str:
    return "compute" if state.reviewer.grade != state.narrated_grade else "export"


def _ref(cited) -> dict | None:
    if cited is None or cited.citation is None:
        return None
    return {"doc": cited.citation.doc, "page": cited.citation.page, "quote": cited.citation.quote}


def build_graph(llm, checkpoint_path: Path, runs_dir: Path = RUNS_DIR):
    """Compile the review graph. `llm` is any LLMClient; `checkpoint_path` is the SQLite file."""
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(checkpoint_path), check_same_thread=False)
    # Checkpoints hold our own Pydantic models. Allow exactly those types on load, nothing else.
    serde = JsonPlusSerializer(allowed_msgpack_modules=[("creditlens.models", name) for name in CHECKPOINT_TYPES])

    def intake(state: ReviewState) -> dict:
        records = load_case(Path(state.case_dir))
        pages = {doc: rec.pages for doc, rec in records.items() if rec.status == "LOADED"}
        return {
            "access_log": access_log(records),
            "pages": pages,
            "audit": state.audit + [node_audit("intake", f"loaded {len(pages)} of {len(records)} documents")],
        }

    def pass0(state: ReviewState) -> dict:
        result = pass0_from_log(state.access_log)
        summary = "blocked: " + "; ".join(result.blocking) if result.blocked else "passed"
        updates = {"audit": state.audit + [node_audit("pass0", summary)]}
        if result.blocked:
            updates["status"] = "BLOCKED"
        return updates

    def classify_node(state: ReviewState) -> dict:
        result = classify(llm, state.pages)
        return {
            "selectors": result.selectors,
            "stage": StageInputs(stage=result.stage),
            "judgement_calls": result.judgement_calls,
            "audit": state.audit + [result.audit],
        }

    def escalate(state: ReviewState) -> dict:
        open_items = [c.model_dump(mode="json") for c in state.judgement_calls if c.status == "OPEN_ESCALATE"]
        decision = interrupt({
            "kind": "escalate",
            "case_id": state.case_id,
            "open_items": open_items,
            "instructions": "Set property_type, recourse, collateral_type and/or stage. Set "
                            "acknowledge_model_questions to true to close model-raised questions.",
        }) or {}

        selectors = (state.selectors or Selectors()).model_copy()
        if "property_type" in decision:
            selectors.property_type = PropertyType(decision["property_type"])
        if "recourse" in decision:
            selectors.recourse = Recourse(decision["recourse"])
        if "collateral_type" in decision:
            selectors.collateral_type = CollateralType(decision["collateral_type"])
        stage_value = Stage(decision["stage"]) if "stage" in decision else (state.stage.stage if state.stage else None)

        resolved_items = {
            "Property type": selectors.property_type is not None,
            "Recourse selector": selectors.recourse is not None,
            "Credit stage": stage_value is not None,
        }
        calls = []
        for call in state.judgement_calls:
            if call.status == "OPEN_ESCALATE":
                closed = resolved_items.get(call.item, call.item == "Model-raised question"
                                            and bool(decision.get("acknowledge_model_questions")))
                if closed:
                    call = JudgementCall(item=call.item, decision=call.decision, rule=call.rule,
                                         status="DECIDED_BY_REVIEWER")
            calls.append(call)
        still_open = any(c.status == "OPEN_ESCALATE" for c in calls)
        return {
            "selectors": selectors,
            "stage": StageInputs(stage=stage_value),
            "judgement_calls": calls,
            "status": "ESCALATED" if still_open else "RUNNING",
            "audit": state.audit + [node_audit("escalate", f"open items remaining: {sum(c.status == 'OPEN_ESCALATE' for c in calls)}")],
        }

    def extract(state: ReviewState) -> dict:
        attempt = state.extract_attempts + 1
        out = extract_once(llm, state.pages, retry_failures=state.pending or None)
        return {
            "raw_extract": out.model_dump(),
            "extract_attempts": attempt,
            "audit": state.audit + [audit_entry("extract", llm, render_documents(state.pages),
                                                f"attempt {attempt}")],
        }

    def verify(state: ReviewState) -> dict:
        out = ExtractOut(**state.raw_extract)
        names = set(ExtractOut.model_fields) if state.extract_attempts == 1 else set(state.pending)
        fields, failures = check_fields(out, state.pages, names=names)
        verified = {**state.verified, **{n: f for n, f in fields.items() if n not in failures}}
        placeholders = {n: ExtractedField(reason_if_missing="citation not verified") for n in failures}
        facts = assemble({**verified, **placeholders})
        return {
            "verified": verified,
            "pending": failures,
            "facts": facts,
            "citation_failures": sorted(failures),
            "audit": state.audit + [node_audit("verify", f"attempt {state.extract_attempts}; failed={sorted(failures)}")],
        }

    def compute_node(state: ReviewState) -> dict:
        stage_inputs = stage_from_facts(state.facts, state.stage.stage if state.stage else None)
        draft = compute(state.facts, state.selectors, stage_inputs, None,
                        citation_failures=state.citation_failures)
        proposal = propose_grade(draft.rubric, state.facts.bank_grade.value)
        reviewer = state.reviewer
        results = compute(
            state.facts, state.selectors, stage_inputs,
            reviewer.grade if reviewer is not None else proposal,
            reason_code=reviewer.reason_code if reviewer is not None else None,
            citation_failures=state.citation_failures,
        )
        return {
            "stage": stage_inputs,
            "results": results,
            "proposed_grade": proposal,
            "audit": state.audit + [node_audit("compute", f"tier={results.tier}; open_gates={results.open_gates}")],
        }

    def narrate_node(state: ReviewState) -> dict:
        result = narrate(llm, state.results, state.selectors, state.facts)
        return {
            "narrative": result.narrative,
            "narrated_grade": state.results.reviewer_grade,
            "audit": state.audit + [result.audit],
        }

    def critic(state: ReviewState) -> dict:
        payload = client_facts(state.results, state.selectors, state.facts)
        gates = narrative_gates(state.narrative, state.results, payload)
        notes = llm_critic(llm, state.narrative)
        results = state.results.model_copy(update={"gates": state.results.gates + gates})
        results.open_gates = sum(g.status != "OK" for g in results.gates)
        return {
            "results": results,
            "critic_notes": notes,
            "audit": state.audit + [node_audit("critic", f"narrative gates: {', '.join(f'{g.id}={g.status}' for g in gates)}; notes={len(notes)}")],
        }

    def human_review(state: ReviewState) -> dict:
        results = state.results
        decision = interrupt({
            "kind": "human_review",
            "case_id": state.case_id,
            "tier": results.tier,
            "rating_action": results.rating_action,
            "proposed_grade": state.proposed_grade,
            "grade_in_use": results.reviewer_grade,
            "open_gates": results.open_gates,
            "gates": [g.model_dump(mode="json") for g in results.gates if g.status != "OK"],
            "exceptions": [f.model_dump(mode="json") for f in results.findings],
            "tests": [t.model_dump(mode="json") for t in results.tests if t.result],
            "narrative": state.narrative,
            "critic_notes": state.critic_notes,
            "citations": {name: _ref(getattr(state.facts, name)) for name in type(state.facts).model_fields
                          if getattr(state.facts, name).citation is not None},
            "instructions": "Provide reviewer, approve (true/false), and optionally grade and reason_code.",
        }) or {}
        # Keep the reviewer's grade from an earlier pass unless this pass changes it
        current = state.reviewer.grade if state.reviewer is not None else state.proposed_grade
        grade = decision.get("grade") or current or ""
        reviewer = ReviewerDecision(
            reviewer=decision.get("reviewer", "unnamed reviewer"),
            grade=grade,
            reason_code=decision.get("reason_code"),
            approved=bool(decision.get("approve", False)),
        )
        return {
            "reviewer": reviewer,
            "audit": state.audit + [node_audit("human_review", f"approved={reviewer.approved}; grade={grade}")],
        }

    def export(state: ReviewState) -> dict:
        final = bool(state.reviewer and state.reviewer.approved and state.results.open_gates == 0)
        status = "FINAL" if final else "DRAFT"
        run_dir = runs_dir / state.case_id
        run_dir.mkdir(parents=True, exist_ok=True)
        audit = state.audit + [node_audit("export", f"status={status}")]
        record = {
            "case_id": state.case_id,
            "status": status,
            "selectors": state.selectors.model_dump(mode="json") if state.selectors else None,
            "stage": state.stage.model_dump(mode="json") if state.stage else None,
            "judgement_calls": [c.model_dump(mode="json") for c in state.judgement_calls],
            "access_log": state.access_log,
            "results": state.results.model_dump(mode="json"),
            "narrative": state.narrative,
            "critic_notes": state.critic_notes,
            "reviewer": state.reviewer.model_dump(mode="json"),
            "facts": state.facts.model_dump(mode="json") if state.facts else {},
        }
        (run_dir / "review.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
        (run_dir / "audit.json").write_text(json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")
        (run_dir / "linesheet.xlsx").write_bytes(build_linesheet(record))
        return {"status": status, "audit": audit}

    builder = StateGraph(ReviewState)
    builder.add_node("intake", intake)
    builder.add_node("pass0", pass0)
    builder.add_node("classify", classify_node)
    builder.add_node("escalate", escalate)
    builder.add_node("extract", extract)
    builder.add_node("verify", verify)
    builder.add_node("compute", compute_node)
    builder.add_node("narrate", narrate_node)
    builder.add_node("critic", critic)
    builder.add_node("human_review", human_review)
    builder.add_node("export", export)

    builder.add_edge(START, "intake")
    builder.add_edge("intake", "pass0")
    builder.add_conditional_edges("pass0", route_pass0, {"blocked": END, "ok": "classify"})
    builder.add_conditional_edges("classify", route_classify, {"escalate": "escalate", "extract": "extract"})
    builder.add_conditional_edges("escalate", route_after_escalate, {"escalate": "escalate", "extract": "extract"})
    builder.add_edge("extract", "verify")
    builder.add_conditional_edges("verify", route_verify, {"extract": "extract", "compute": "compute"})
    builder.add_edge("compute", "narrate")
    builder.add_edge("narrate", "critic")
    builder.add_edge("critic", "human_review")
    builder.add_conditional_edges("human_review", route_human, {"compute": "compute", "export": "export"})
    builder.add_edge("export", END)

    return builder.compile(checkpointer=SqliteSaver(conn, serde=serde))


class ReviewRunner:
    """Start, pause, resume and inspect a review. One thread per case run."""

    def __init__(self, llm, checkpoint_path: Path = ROOT / "data" / "runs" / "checkpoints.sqlite",
                 runs_dir: Path = RUNS_DIR):
        self.graph = build_graph(llm, checkpoint_path, runs_dir)

    def start(self, case_id: str, case_dir: Path, thread_id: str | None = None) -> dict:
        config = {"configurable": {"thread_id": thread_id or case_id}}
        out = self.graph.invoke({"case_id": case_id, "case_dir": str(case_dir)}, config)
        return self._summary(out, config)

    def resume(self, thread_id: str, decision: dict) -> dict:
        config = {"configurable": {"thread_id": thread_id}}
        out = self.graph.invoke(Command(resume=decision), config)
        return self._summary(out, config)

    def snapshot(self, thread_id: str) -> ReviewState:
        return ReviewState(**self.graph.get_state({"configurable": {"thread_id": thread_id}}).values)

    def _summary(self, out: dict, config) -> dict:
        pending = out.get("__interrupt__")
        if pending:
            return {"status": out.get("status", "RUNNING"), "paused": True, "payload": pending[0].value}
        return {"status": out["status"], "paused": False, "payload": None}


# ---------- command line ----------

def _prompt(label: str, allowed: list[str] | None = None) -> str:
    while True:
        value = input(f"{label}{' ' + str(allowed) if allowed else ''}: ").strip()
        if not allowed or value in allowed or value == "":
            return value
        print(f"  choose one of {allowed}")


def _interactive_decision(payload: dict) -> dict:
    if payload["kind"] == "escalate":
        print("\nOpen items for the reviewer:")
        for item in payload["open_items"]:
            print(f"  - {item['item']}: {item['decision']}")
        decision = {}
        for key, allowed in [
            ("property_type", ["multifamily", "retail_anchored", "office", "industrial", "hotel", "special_purpose"]),
            ("recourse", ["recourse", "non_recourse"]),
            ("collateral_type", ["raw_land", "land_development", "construction_commercial_multifamily", "improved_property"]),
            ("stage", ["stabilized", "lease_up", "construction", "workout"]),
        ]:
            value = _prompt(f"  {key} (blank to skip)", allowed)
            if value:
                decision[key] = value
        if _prompt("  acknowledge model-raised questions? (yes/no)", ["yes", "no", ""]) == "yes":
            decision["acknowledge_model_questions"] = True
        return decision

    print(f"\nTier: {payload['tier']}   Rating action: {payload['rating_action']}   Proposed grade: {payload['proposed_grade']}")
    print(f"Open gates: {payload['open_gates']}")
    for gate in payload["gates"]:
        print(f"  {gate['id']} {gate['status']}: {gate['message']}")
    for name, text in payload["narrative"].items():
        print(f"\n[{name}]\n{text}")
    decision = {"reviewer": _prompt("Reviewer name") or "reviewer"}
    decision["approve"] = _prompt("Approve? (yes/no)", ["yes", "no"]) == "yes"
    grade = _prompt(f"Grade (blank keeps {payload['proposed_grade']})")
    if grade:
        decision["grade"] = grade
    reason = _prompt("Override reason code (blank if none)")
    if reason:
        decision["reason_code"] = reason
    return decision


def main(argv: list[str] | None = None) -> int:
    from creditlens.agents.llm import make_client

    parser = argparse.ArgumentParser(description="Run a CreditLens review for one case.")
    parser.add_argument("--case", required=True, help="case id, e.g. case_02")
    parser.add_argument("--case-dir", type=Path, help="folder with the case PDFs (default data/synthetic/<case>)")
    parser.add_argument("--decisions", type=Path, help="JSON list of decisions for each pause, in order (non-interactive)")
    args = parser.parse_args(argv)

    case_dir = args.case_dir or SYNTHETIC_DIR / args.case
    scripted = json.loads(args.decisions.read_text(encoding="utf-8")) if args.decisions else None
    runner = ReviewRunner(make_client())
    result = runner.start(args.case, case_dir)
    while result["paused"]:
        if scripted is None:
            decision = _interactive_decision(result["payload"])
        elif scripted:
            decision = scripted.pop(0)
        else:
            print("Paused and no scripted decision left:", json.dumps(result["payload"], indent=2)[:2000])
            return 2
        result = runner.resume(args.case, decision)
    print(f"\n{args.case}: {result['status']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
