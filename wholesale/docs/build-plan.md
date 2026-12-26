# Build Plan — tonight to tomorrow EOD (IST)

Total focused time ≈ 12–13 hours. Interview prep is interleaved so each build phase becomes a talking point.

| # | When (IST) | Phase | Output | Done when |
| --- | --- | --- | --- | --- |
| 0 | Sun 21:00–21:45 | Scaffold | Repo, venv, deps, `.gitignore` (incl. `private-reference/`, `.env`), `config/policy.yaml`, Pydantic models | `pytest` runs (0 tests) |
| 1 | Sun 21:45–23:30 | Rules engine | ratios, section5, rubric (STEP 0 + table + input-needed + override), tier, gates | Unit tests + **all 4 golden cases pass** |
| — | Sun 23:30–00:00 | Prep | Read `interview-prep.md` §1–3; say the 90-sec answer aloud twice | |
| 2 | Mon 08:00–09:30 | Synthetic docs | `make_synthetic_docs.py` (reportlab) builds PDFs per case from `case.json`; loader + legibility check | PDFs open; every ground-truth number findable by text search |
| 3 | Mon 09:30–12:00 | Agent nodes | LLM factory (Claude/GPT switch), classify (+ judgement calls), extract (structured output + citations), citation verifier, narrate, critic | case_01 extraction matches ground truth on Claude |
| 4 | Mon 12:00–13:00 | Lunch + prep | `interview-prep.md` §4–5 (LangGraph Q&A) | |
| 5 | Mon 13:00–15:00 | Graph | `graph.py`: StateGraph, conditional edges (pass0, escalate, verify retry), `interrupt` for escalate + human review, SQLite checkpointer, audit log, CLI | case_01–04 run end to end; case_04 stops BLOCKED; case_02 pauses for review |
| 6 | Mon 15:00–16:30 | Demo UI + export | Streamlit: pick case → run → see facts with citations, tests, grade, tier, gates → approve/override → download linesheet.xlsx + audit.json | Live demo works in < 2 min |
| 7 | Mon 16:30–17:30 | Model-agnostic check | Run all cases on Claude and GPT; small table of extraction accuracy, citation pass rate, grade match | Table in README |
| 8 | Mon 17:30–18:30 | README + diagram | Problem, architecture diagram, design decisions, how to run, limitations, roadmap | Repo readable in 3 minutes |
| 9 | Mon 18:30–19:30 | Mock interview | Explain the repo end to end; answer the 15 questions in `interview-prep.md` | Comfortable without notes |

## Definition of done (MVP)
- [ ] Golden tests pass (deterministic, no LLM)
- [ ] One command runs a case end to end with human approval
- [ ] Every number in the output has a verified citation or "Not stated"
- [ ] Same graph runs on Claude and GPT via env var
- [ ] Streamlit demo + Excel linesheet export
- [ ] README with architecture and honest limitations

## Cut list (in this order if behind schedule)
1. Drop Phase 7 table → just show it runs on both models.
2. Drop Excel export → show JSON + Streamlit.
3. Drop the LLM critic → keep deterministic narrative checks.
4. Drop Streamlit → CLI with `interrupt` prompts in the terminal.
**Never cut:** rules engine tests, citations, human interrupt.

## Stretch (after tomorrow)
OCR for scanned PDFs · RAG over a policy PDF with section citations · Langfuse tracing · eval harness across models · C&I module · retail mortgage/HELOC module (see `private-reference/retail-roadmap-v0.2.md` for concepts only) · QA/QC reviewer agent that re-checks a completed review against documents and logs A/B/C notes (citation / reconciliation / error).
