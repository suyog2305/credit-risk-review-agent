# CreditLens Architecture

## 1. Flow

```
            ┌──────────────┐
  START ──► │ 1 intake     │  load PDFs → pages, page index, legibility check (deterministic)
            └──────┬───────┘
                   ▼
            ┌──────────────┐  any rating-determinative doc unreadable/missing?
            │ 2 pass0      │──── yes ──► END (status=BLOCKED, access log)
            └──────┬───────┘
                   ▼
            ┌──────────────┐  LLM: property type, recourse, collateral type,
            │ 3 classify   │       credit stage + judgement-call list
            └──────┬───────┘
                   │ any "OPEN_ESCALATE"? ── yes ──► 3a escalate (interrupt: human decides) ─┐
                   ▼                                                                          │
            ┌──────────────┐  LLM structured output: every field = value + citation           │
            │ 4 extract    │ ◄────────────────────────────────────────────────────────────────┘
            └──────┬───────┘
                   ▼
            ┌──────────────┐  deterministic: quote found on cited page? number in quote?
            │ 5 verify     │── failures > 0 and retries < 2 ──► back to 4 with failure list
            └──────┬───────┘
                   ▼
            ┌──────────────┐  deterministic rules engine:
            │ 6 compute    │  ratios → section5 → rubric (STEP 0 + rules) → tier → gates
            └──────┬───────┘
                   ▼
            ┌──────────────┐  LLM: narrative + findings wording, ONLY from computed facts
            │ 7 narrate    │
            └──────┬───────┘
                   ▼
            ┌──────────────┐  LLM critic + deterministic checks: narrative numbers match
            │ 8 qa_critic  │  computed numbers, no banned words, grade stated once
            └──────┬───────┘
                   ▼
            ┌──────────────┐  interrupt(): reviewer sees tier, gates, citations;
            │ 9 human_review│ approves / edits / overrides (≤2 notches + reason code)
            └──────┬───────┘
                   ▼
            ┌──────────────┐  re-run rules with overrides → linesheet.xlsx + audit.json
            │ 10 export    │  status = FINAL only if gates all OK and signed
            └──────────────┘
```

## 2. State (Pydantic, the single object passed between nodes)

```python
class Citation(BaseModel):
    doc: str; page: int; quote: str

class Field(BaseModel):
    value: float | str | None
    citation: Citation | None
    reason_if_missing: str | None = None   # "Not stated" etc.

class JudgementCall(BaseModel):
    item: str; decision: str; rule: str | None
    status: Literal["DECIDED_BY_RULE", "OPEN_ESCALATE"]

class ReviewState(BaseModel):
    case_id: str
    pages: dict[str, list[str]]            # doc -> page texts
    access_log: list[dict]                 # doc, status, legible
    status: Literal["RUNNING","BLOCKED","ESCALATED","DRAFT","FINAL"]
    selectors: Selectors | None            # property_type, recourse, collateral_type
    stage: StageInputs | None              # stage, on_plan, carried, stabilized_dscr
    judgement_calls: list[JudgementCall] = []
    facts: LoanFacts | None                # all extracted Fields
    citation_failures: list[str] = []
    extract_attempts: int = 0
    results: RulesResults | None           # ratios, tests, rubric, tier, gates
    narrative: dict[str, str] = {}
    critic_notes: list[str] = []
    reviewer: ReviewerDecision | None      # name, date, override grade, reason, approve
    audit: list[dict] = []                 # every node appends {node, ts, model, inputs_hash, summary}
```

## 3. Why each node is LLM or deterministic

| Node | Type | Reason |
| --- | --- | --- |
| intake, pass0, verify, compute, export | Deterministic | Must be reproducible and auditable |
| classify, extract, narrate | LLM | Reading unstructured documents and writing prose |
| qa_critic | Hybrid | LLM judges tone/coherence; code checks numbers and banned words |
| escalate, human_review | Human (interrupt) | Accountability; judgement the policy does not answer |

## 4. LangGraph specifics to implement (and to talk about)
- `StateGraph(ReviewState)` with conditional edges after `pass0`, `classify` and `verify`.
- `interrupt()` inside `escalate` and `human_review`; resume with `Command(resume=...)`.
- `SqliteSaver` checkpointer, `thread_id = case_id`, so a paused review survives a restart and the reviewer can resume later.
- Bounded retry loop: `verify → extract` at most 2 times; then continue with failed fields set to `None` ("citation not verified") and a gate flag.
- `with_structured_output(LoanFacts)` for extraction, so the model must return the schema.
- Provider switch via `init_chat_model(f"{provider}:{model}")`; the same graph runs on Claude or GPT. Temperature 0.
- Every node writes an audit entry (node, timestamp, model, prompt version, input hash, output summary).

## 5. Guardrails
- Input: only documents in the case folder; page-level text, so every citation is checkable.
- Output: Pydantic validation; citation verifier; numbers in narrative must equal computed numbers (regex compare); banned client-text terms (tier, gate, rubric, rule number).
- Process: stop conditions (BLOCKED, ESCALATED); override cap enforced in code; sign-off only by the human.

## 6. Self-improvement loop (design, MVP stores the data)
Reviewer edits and overrides are saved as `corrections.jsonl` (field, agent value, reviewer value, reason). In an interview: these become new deterministic checks ("error traps") and regression test cases, so the system improves through versioned rules, not by silently retraining.

## 7. Stretch components
- OCR for scanned PDFs (pytesseract) with OCR-derived figures flagged for human verification.
- RAG over the policy document (vector index) so the classify node cites the policy section behind each judgement call.
- Eval harness: run all cases on Claude and GPT, report extraction accuracy, citation pass rate and grade agreement.
- Langfuse tracing for every LLM call.
- C&I template (EBITDA, post-tax DSCR, FCCR, leverage) and a retail mortgage/HELOC module.
