"""MCP server exposing the three read-only tools.

MCP (Model Context Protocol) is a standard way to hand an agent a menu of tools.
Two ways to run it:
  stdio (default): the agent starts it as a child process and talks over stdin/stdout
  --http:          a long-running web service on port 8000 at /mcp, which is how it runs in
                   Azure Container Apps, inside the private network

"""
from __future__ import annotations

import os

from mcp.server.mcpserver import MCPServer

from mqc.audit.logger import make_audit
from mqc.config import load_settings
from mqc.sources.local_folder import make_source
from mqc.tools.service import LoanToolService


def build_server() -> MCPServer:
    settings = load_settings()
    audit = make_audit(settings, run_id=os.environ.get("MQC_RUN_ID"), component="mcp_server")
    svc = LoanToolService(settings, make_source(settings), audit,
                          agent=os.environ.get("MQC_AGENT", "income_check"))
    server = MCPServer(name="mqc-loan-reader", version="0.1.0",
                       instructions="Read-only access to sampled dummy loans. No tool can change data.")

    @server.tool(description="Tape fields for one sampled loan (only the fields this agent may see).")
    def get_loan(loan_id: str, run_id: str | None = None) -> dict:
        return svc.get_loan(loan_id, client_run_id=run_id)

    @server.tool(description="List a sampled loan's documents: id, type, page count, tax year.")
    def list_documents(loan_id: str, run_id: str | None = None) -> dict:
        return {"documents": svc.list_documents(loan_id, client_run_id=run_id)}

    @server.tool(description="Text of chosen pages of one document, each labelled with its page number.")
    def get_pages(loan_id: str, doc_id: str, pages: list[int] | None = None, run_id: str | None = None) -> dict:
        return {"pages": svc.get_pages(loan_id, doc_id, pages, client_run_id=run_id)}

    @server.tool(description="Find the pages of a sampled loan's documents that best match a few words.")
    def search_pages(loan_id: str, query: str, top: int = 3, run_id: str | None = None) -> dict:
        return {"hits": svc.search_pages(loan_id, query, top, client_run_id=run_id)}

    return server


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--http", action="store_true", help="serve over HTTP instead of stdio")
    ap.add_argument("--host", default=os.environ.get("MQC_MCP_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("MQC_MCP_PORT", 8000)))
    a = ap.parse_args(argv)
    server = build_server()
    if not a.http:
        server.run("stdio")
        return
    security = None
    hosts = [h for h in os.environ.get("MQC_ALLOWED_HOSTS", "").split(",") if h]
    if hosts:   # only accept requests addressed to these host names
        from mcp.server.transport_security import TransportSecuritySettings
        security = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts)
    server.run("streamable-http", host=a.host, port=a.port, transport_security=security)


if __name__ == "__main__":
    main()
