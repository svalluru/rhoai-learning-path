"""Policy-docs MCP server (UC27 sample). Read-only by default: every tool is annotated
readOnlyHint=True. Set ENABLE_WRITE_TOOLS=true to add a mutating tool and watch the
"Read only tools" badge disappear in verify_mcp_trust.py.

Transport: streamable HTTP at /mcp. TLS when TLS_CERT_FILE/TLS_KEY_FILE are set (OpenShift
service-serving certificate) - the basis of the "Secure endpoint" badge."""
import os
import re
from pathlib import Path

import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

DOCS = Path(os.getenv("KNOWLEDGE_DIR", "/opt/app/data/policies"))
RO = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

kwargs = {"stateless_http": True}
try:  # mcp>=1.13: allow in-cluster Host headers (Service DNS) instead of localhost only
    from mcp.server.transport_security import TransportSecuritySettings
    kwargs["transport_security"] = TransportSecuritySettings(enable_dns_rebinding_protection=False)
except ImportError:
    pass
mcp = FastMCP("policy-docs", **kwargs)


def _safe(name: str) -> Path | None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.md", name):
        return None
    p = DOCS / name
    return p if p.is_file() else None


@mcp.tool(annotations=RO, description="List available internal policy documents.")
def list_policies() -> list[str]:
    return sorted(p.name for p in DOCS.glob("*.md"))


@mcp.tool(annotations=RO, description="Return the full text of one policy document by file name.")
def get_policy(name: str) -> str:
    p = _safe(name)
    return p.read_text()[:20000] if p else f"not found: {name}"


@mcp.tool(annotations=RO, description="Case-insensitive keyword search; returns matching lines with document names.")
def search_policies(query: str, limit: int = 10) -> list[dict]:
    terms = [t for t in re.findall(r"\w+", query.lower()) if len(t) > 2]
    hits = []
    for p in sorted(DOCS.glob("*.md")):
        for line in p.read_text().splitlines():
            score = sum(t in line.lower() for t in terms)
            if score:
                hits.append({"doc": p.name, "score": score, "line": line.strip()[:300]})
    return sorted(hits, key=lambda h: -h["score"])[: max(1, min(limit, 50))]


if os.getenv("ENABLE_WRITE_TOOLS", "false").lower() == "true":
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True),
              description="Overwrite a policy document (demo of a mutating tool).")
    def update_policy(name: str, content: str) -> str:
        p = DOCS / name
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.md", name):
            return "invalid name"
        p.write_text(content)
        return f"updated {name}"


def main():
    app = mcp.streamable_http_app()
    cert, key = os.getenv("TLS_CERT_FILE"), os.getenv("TLS_KEY_FILE")
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8443" if cert else "8080")),
                ssl_certfile=cert or None, ssl_keyfile=key or None, log_level="info")


if __name__ == "__main__":
    main()
