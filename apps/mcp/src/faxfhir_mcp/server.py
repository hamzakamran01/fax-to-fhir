"""FaxToFHIR MCP server (F14, P1). Scaffold only.

Planned least-privilege tools (docs/PLAN.md, Phase 4):

    search_patient        read-only
    list_review_queue     read-only
    get_referral_draft    read-only
    request_missing_info  write; requires a human approval token

Rules: OAuth-scoped, no tool ever writes to the EHR directly, every call is an
audit event, tool results never echo raw OCR text beyond what the caller's role
may see. Phase 0 exposes only a ``ping`` tool to prove the wiring.
"""

from __future__ import annotations

from mcp.server import MCPServer

from faxfhir_core import __version__ as core_version

server: MCPServer = MCPServer(
    name="faxfhir",
    title="FaxToFHIR",
    instructions="Referral intake tools. Read-only in this version.",
    version="0.0.0",
)


@server.tool(description="Health check. Returns the server and core package versions.")
def ping() -> dict[str, str]:
    return {"status": "ok", "core_version": core_version}


def run() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    run()
