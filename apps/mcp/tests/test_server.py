import asyncio

from faxfhir_mcp.server import ping, server


def test_ping() -> None:
    assert ping()["status"] == "ok"


def test_only_scaffold_tools_are_registered() -> None:
    tools = asyncio.run(server.list_tools())
    assert [t.name for t in tools] == ["ping"]
