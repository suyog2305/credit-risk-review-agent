"""Wires the pieces together for one run: settings, audit log, tools, model layer, agent."""
from __future__ import annotations

from mqc.agents.income_check.agent import IncomeCheckAgent
from mqc.audit.logger import code_version, make_audit
from mqc.config import load_bank_models, load_settings
from mqc.llm.router import ModelRouter
from mqc.sources.local_folder import make_source
from mqc.tools.client import InProcessToolClient, McpHttpToolClient, McpToolClient
from mqc.tools.service import LoanToolService


async def review(loan_ids: list[str], settings_path=None, transport: str | None = None, mock=None):
    settings = load_settings(settings_path)
    bank = load_bank_models(settings)
    audit = make_audit(settings)
    transport = transport or settings.tools.transport
    audit.log("run_started", environment=settings.environment, model_mode=settings.model_mode,
              bank=bank.bank, transport=transport, code_version=code_version(),
              settings_file=str(settings_path or "default"), loans=loan_ids)
    router = ModelRouter(settings, bank, audit, mock=mock)
    if transport == "mcp_http":
        if not settings.tools.url:
            raise RuntimeError("tools.url is empty: set MQC_MCP_URL for mcp_http")
        client = McpHttpToolClient(settings.tools.url, audit.run_id)
    elif transport == "mcp_stdio":
        client = McpToolClient(audit.run_id, settings_path=settings_path)
    else:
        client = InProcessToolClient(LoanToolService(settings, make_source(settings), audit))
    findings = []
    async with client as tools:
        agent = IncomeCheckAgent(settings, tools, router, audit)
        for lid in loan_ids:
            findings.append(await agent.run(lid))
    return findings, dict(router.usage), audit
