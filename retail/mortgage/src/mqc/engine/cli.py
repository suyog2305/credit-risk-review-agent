"""Wiring for the command line. Free to run: mock model, local files, no cloud."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from mqc.audit.logger import make_audit
from mqc.config import REPO_ROOT, load_settings
from mqc.engine.sampling import write_sample_file
from mqc.engine.service import QCEngine
from mqc.engine.wiring import connected_engine

OUTSIDE = REPO_ROOT / "data/dummy_bank/outside_review/outside_reviewer_findings.csv"


async def main(command: str, settings_path, audit_type: str, review_date: date, write=None, cycle=None,
               run_judgment: bool = True) -> dict:
    settings = load_settings(settings_path)
    if command in ("sample", "summary", "report"):
        engine = QCEngine.from_settings(settings, audit=make_audit(settings, component="qc_engine"))
        if command == "sample":
            sel = engine.plan_sample(audit_type, review_date)
            if write:
                write_sample_file(sel, write)
            return {"population": sel.population, "target_size": sel.target_size,
                    "suggested_statistical_size": sel.suggested_statistical_size, "counts": sel.counts,
                    "picks": [p.__dict__ for p in sel.picks]}
        if command == "summary":
            return engine.summary(cycle)
        rep = engine.report(cycle)
        if write:
            from mqc.engine.reports import to_csv, to_json
            Path(write).write_text(to_csv(rep) if str(write).endswith(".csv") else to_json(rep))
        return rep

    from mqc.engine.outside import load_findings
    outside = load_findings(OUTSIDE)
    async with connected_engine(settings_path, audit_type=audit_type, review_date=review_date,
                                extra_loans=[f["loan_id"] for f in outside]) as engine:
        if command == "run":
            cid = await engine.run_cycle(audit_type, review_date, run_judgment=run_judgment)
            if run_judgment:
                for rv in engine.store.reviews(cid):
                    engine.draft_memo(rv["review_id"])
            return engine.summary(cid)
        if command == "outside":
            return await engine.compare_outside_review(audit_type, review_date, "Dummy outside reviewer", outside)
    raise ValueError(f"unknown command {command}")
