"""MCP tools end to end: MCP server -> real API app (in process) -> Postgres -> outreach relay.

The API verifies real signed staff tokens and applies roles, idempotency and the
audit chain; only Medplum is faked. Synthetic values only.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import httpx
import pytest
from mcp import Client
from mcp.types import CallToolResult
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_mcp.backend import Backend
from faxfhir_mcp.server import build_server
from faxfhir_mcp.settings import McpSettings
from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import AuditEvent, OutreachRequest
from faxfhir_worker.outreach_relay import OutreachRelay
from faxfhir_worker.relay import RelayResult

from .review_seed import result_json, seed

pytestmark = pytest.mark.integration


def mcp_for(env: dict[str, Any], pid: str) -> Any:
    app = env["http"].app
    token = env["token"](pid)["Authorization"].removeprefix("Bearer ")

    def fhir(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.test":
            raise AssertionError("routed below")
        return httpx.Response(200, json={"resourceType": "Bundle", "entry": []})

    class Router(httpx.AsyncBaseTransport):
        def __init__(self) -> None:
            self.api = httpx.ASGITransport(app=app)
            self.fhir = httpx.MockTransport(fhir)

        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.url.host == "api.test":
                return await self.api.handle_async_request(request)
            return await self.fhir.handle_async_request(request)

    backend = Backend(api_url="http://api.test", fhir_url="http://fhir.test/R4", transport=Router())
    settings = McpSettings(approval_secret=SecretStr("k" * 32), web_url="http://app.test")
    return build_server(settings, backend=backend, token_provider=lambda: token)


def call(server: Any, tool: str, args: dict[str, Any]) -> CallToolResult:
    async def go() -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool(tool, args)

    return asyncio.run(go())


def ok(result: CallToolResult) -> dict[str, Any]:
    assert not result.is_error, result.content
    content: dict[str, Any] | None = result.structured_content
    assert content is not None
    return content


def test_assistant_reads_the_queue_and_records_an_approved_request(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"], result=result_json(coverage={}))
    server = mcp_for(env, "rev")

    queue = ok(call(server, "list_review_queue", {"limit": 10}))
    assert [i["document_id"] for i in queue["items"]] == [str(doc_id)]
    draft = ok(call(server, "get_referral_draft", {"document_id": str(doc_id)}))
    assert draft["segments"][0]["missing_information"] == ["insurance", "clinical_notes"]
    assert draft["segments"][0]["fields"]["patient.family_name"]["value"] == "Quillfeather"

    prepared = ok(call(server, "request_missing_info", {"document_id": str(doc_id)}))
    assert prepared["status"] == "approval_required"
    with session_scope(session_factory) as session:
        assert session.execute(select(OutreachRequest)).first() is None

    args = {"document_id": str(doc_id), "approval_token": prepared["approval_token"]}
    recorded = ok(call(server, "request_missing_info", args))
    assert recorded["status"] == "recorded"
    assert ok(call(server, "request_missing_info", args))["replayed"] is True

    relay = OutreachRelay(
        session_factory=session_factory, fhir=env["fhir"], store=env["store"], worker_id="o1"
    )
    assert relay.run_once() is RelayResult.WRITTEN
    with session_scope(session_factory) as session:
        row = session.execute(select(OutreachRequest)).scalar_one()
        assert str(row.id) == recorded["request_id"]
        assert row.requested_by == "rev"
        assert row.request["letter"] == prepared["letter"]
        actions = list(session.execute(select(AuditEvent.action)).scalars())
        assert actions.count("outreach.requested") == 1
        assert verify_chain(session).ok


def test_roles_and_assignment_still_apply_through_mcp(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
    outsider = mcp_for(env, "nobody")
    refused = call(outsider, "list_review_queue", {})
    assert refused.is_error

    prepared = ok(call(mcp_for(env, "rev"), "request_missing_info", {"document_id": str(doc_id)}))
    stolen = {"document_id": str(doc_id), "approval_token": prepared["approval_token"]}
    assert call(mcp_for(env, "rev2"), "request_missing_info", stolen).is_error

    missing = call(mcp_for(env, "rev"), "get_referral_draft", {"document_id": str(uuid.uuid4())})
    assert missing.is_error
    with session_scope(session_factory) as session:
        assert session.execute(select(OutreachRequest)).first() is None
