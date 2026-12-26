# 0002: Read-only MCP tools and a citation guardrail

Date: 2026-12-25

**Decision.** Agents reach data only through MCP tools backed by read-only adapters.
Every finding must quote the page it relies on, and the quote is checked against the
page text before the finding is kept.

**Why.** It limits what an agent can touch, makes every answer traceable to evidence,
and lets the storage move from a local folder to Azure Blob or SharePoint by swapping
the adapter.
