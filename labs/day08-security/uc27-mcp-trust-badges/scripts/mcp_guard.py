"""Agent-side enforcement of the MCP allowlist (UC27).

    guard = MCPGuard.from_env()                    # MCP_ALLOWLIST=/etc/mcp/allowlist.json, AGENT_ENVIRONMENT=production
    guard.assert_trusted("policy-docs", url)       # raises UntrustedMCPServer
    result = await guard.call_tool("policy-docs", "search_policies", {"query": "travel"})

Agents never connect to an MCP server or call a tool that is not on the allowlist for their
environment, and the URL must match the one that was verified (no swapping endpoints)."""
from __future__ import annotations

import json
import os
from pathlib import Path


class UntrustedMCPServer(PermissionError):
    pass


class MCPGuard:
    def __init__(self, allowlist: dict, environment: str):
        if environment not in allowlist:
            raise ValueError(f"environment {environment!r} not in allowlist {list(allowlist)}")
        self.environment = environment
        self.servers = {s["name"]: s for s in allowlist[environment]}

    @classmethod
    def from_env(cls) -> "MCPGuard":
        path = os.getenv("MCP_ALLOWLIST", "/etc/mcp/allowlist.json")
        return cls(json.loads(Path(path).read_text()), os.getenv("AGENT_ENVIRONMENT", "production"))

    def assert_trusted(self, name: str, url: str | None = None, tool: str | None = None) -> dict:
        s = self.servers.get(name)
        if s is None:
            raise UntrustedMCPServer(f"MCP server {name!r} is not trusted for {self.environment}")
        if url and s.get("url") and url.rstrip("/") != s["url"].rstrip("/"):
            raise UntrustedMCPServer(f"URL {url} differs from verified URL {s['url']}")
        if tool and s.get("tools") and tool not in s["tools"]:
            raise UntrustedMCPServer(f"tool {tool!r} on {name!r} was not verified/reviewed")
        return s

    async def call_tool(self, name: str, tool: str, args: dict, headers: dict | None = None):
        s = self.assert_trusted(name, tool=tool)
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client
        async with streamablehttp_client(s["url"], headers=headers) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await session.call_tool(tool, args)
