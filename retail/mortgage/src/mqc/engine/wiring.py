"""Builds a QC engine with its document reader connected: tools scoped to the loans under review,
the model router, and the QC pack's prompts. One place, used by the command line, benches, tests and screen."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date

from mqc.audit.logger import make_audit
from mqc.config import load_bank_models, load_settings
from mqc.engine.judgment import JudgmentEnv
from mqc.engine.service import QCEngine


@asynccontextmanager
async def connected_engine(settings_path=None, store_path=None, audit_type="post_closing",
                           review_date: date = date(2026, 11, 30), extra_loans=(), mock=None):
    from mqc.llm.router import ModelRouter
    from mqc.sources.local_folder import make_source
    from mqc.tools.client import InProcessToolClient
    from mqc.tools.service import LoanToolService

    settings = load_settings(settings_path)
    audit = make_audit(settings, component="qc_engine")
    engine = QCEngine.from_settings(settings, audit=audit, store_path=store_path)
    scope = {p.loan_id for p in engine.plan_sample(audit_type, review_date).picks} | set(extra_loans)
    router = ModelRouter(settings, load_bank_models(settings), audit, mock=mock)
    tools = LoanToolService(settings, make_source(settings), audit, sample=scope)
    async with InProcessToolClient(tools) as client:
        engine.judgment_env = JudgmentEnv(settings, client, router, audit, engine.pack.root / "prompts")
        engine.router = router
        yield engine
