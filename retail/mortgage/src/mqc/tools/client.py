"""How an agent reaches the tools. Two ways in, same tools behind both:

- McpToolClient: starts the MCP server as a child process and speaks the protocol (the real path)
- McpHttpToolClient: talks to an MCP server already running as a web service (Azure Container Apps)
- InProcessToolClient: calls the same service directly (fast unit tests)
"""
from __future__ import annotations

import json
import os
import sys
from contextlib import AsyncExitStack

from mqc.config import REPO_ROOT


class InProcessToolClient:
    def __init__(self, service):
        self.svc = service

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get_loan(self, loan_id):
        return self.svc.get_loan(loan_id)

    async def list_documents(self, loan_id):
        return self.svc.list_documents(loan_id)

    async def get_pages(self, loan_id, doc_id, pages=None):
        return self.svc.get_pages(loan_id, doc_id, pages)


class McpToolClient:
    def __init__(self, run_id: str, agent: str = "income_check", settings_path: str | None = None):
        self.run_id, self.agent, self.settings_path = run_id, agent, settings_path
        self._stack = AsyncExitStack()
        self.session = None

    async def __aenter__(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src"), "MQC_RUN_ID": self.run_id,
               "MQC_AGENT": self.agent}
        if self.settings_path:
            env["MQC_SETTINGS"] = str(self.settings_path)
        params = StdioServerParameters(command=sys.executable, args=["-m", "mqc.mcp_server.server"],
                                       env=env, cwd=str(REPO_ROOT))
        read, write = await self._stack.enter_async_context(stdio_client(params))
        self.session = await self._stack.enter_async_context(ClientSession(read, write))
        await self.session.initialize()
        return self

    async def __aexit__(self, *exc):
        await self._stack.aclose()
        return False

    async def _call(self, name, args):
        res = await self.session.call_tool(name, {**args, "run_id": self.run_id})
        if getattr(res, "isError", False):
            msg = " ".join(getattr(c, "text", "") for c in res.content)
            raise RuntimeError(f"tool {name} failed: {msg}")
        if getattr(res, "structuredContent", None):
            data = res.structuredContent
        else:
            data = json.loads(res.content[0].text)
        return data.get("result", data) if isinstance(data, dict) and set(data) == {"result"} else data

    async def get_loan(self, loan_id):
        return await self._call("get_loan", {"loan_id": loan_id})

    async def list_documents(self, loan_id):
        return (await self._call("list_documents", {"loan_id": loan_id}))["documents"]

    async def get_pages(self, loan_id, doc_id, pages=None):
        return (await self._call("get_pages", {"loan_id": loan_id, "doc_id": doc_id, "pages": pages}))["pages"]


class McpHttpToolClient(McpToolClient):
    def __init__(self, url: str, run_id: str, agent: str = "income_check"):
        super().__init__(run_id, agent)
        self.url = url

    async def __aenter__(self):
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        streams = await self._stack.enter_async_context(streamable_http_client(self.url))
        read, write = streams[0], streams[1]
        self.session = await self._stack.enter_async_context(ClientSession(read, write))
        await self.session.initialize()
        return self
