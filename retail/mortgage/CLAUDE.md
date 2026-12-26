# House rules for this repo

- Dummy data only. No real names, documents, banks, employers or clients, ever.
- No secrets in the repo. Settings name where a secret lives; code fetches it.
- Agents reach data only through the MCP tools. No direct file, database or storage access from agent code.
- Agents never name a model; they name a step routed by `config/models.yaml`.
- Every pass or fail finding needs page citations that pass the guardrail.
- The model reads and quotes; plain code does calculations and pass/fail.
- Log every tool call, model call and finding to the audit log.
- Before every commit: `python -m pytest`, `PYTHONPATH=src python tests/bench/run_bench.py` and `python tests/bench/run_engine_bench.py` must all pass.
- QC logic (tests, thresholds, prompts, sample rules, audit types) lives in `qc_config/`. Change the pack, not the engine core; a new check is a registered plug-in (see docs/decisions/0006).
- Work one plan step at a time, in plan mode first; check the step's "done when" line before moving on.
