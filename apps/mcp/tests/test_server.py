"""MCP tools in-process against a fake API and Medplum (httpx MockTransport). Synthetic data."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import httpx
import pytest
from mcp import Client
from mcp.types import CallToolResult, ElicitRequestParams, ElicitResult
from pydantic import SecretStr

from faxfhir_mcp.backend import Backend
from faxfhir_mcp.server import ApiTokenVerifier, build_server
from faxfhir_mcp.settings import McpSettings

DOC = uuid.UUID("018f0000-0000-7000-8000-0000000000d1")
COORDINATOR = "tok-coordinator"
ADMIN = "tok-admin"
SECRET = "s" * 32

ME = {
    COORDINATOR: {
        "practitioner": "Practitioner/p1",
        "role": "coordinator",
        "permissions": ["document:review", "outreach:request", "queue:view"],
    },
    ADMIN: {"practitioner": "Practitioner/p9", "role": "admin", "permissions": ["metrics:view"]},
}


class FakeBackend:
    """The API and Medplum routes the tools use, with a log of what was asked."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.posted: list[dict[str, Any]] = []
        self.keys: set[str] = set()
        self.surname = "Quillfeather"

    def handle(self, request: httpx.Request) -> httpx.Response:
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        path = request.url.path
        self.calls.append((request.method, path))
        if token not in ME:
            return httpx.Response(401, json={"detail": {"reason": "invalid_token"}})
        if path == "/v1/me":
            return httpx.Response(200, json=ME[token])
        if path == "/v1/queue":
            return httpx.Response(200, json={"items": [QUEUE_ITEM], "total": 1})
        if path == f"/v1/documents/{DOC}":
            return httpx.Response(200, json=DETAIL)
        if path == f"/v1/documents/{DOC}/outreach" and request.method == "GET":
            return httpx.Response(200, json=OUTREACH)
        if path == f"/v1/documents/{DOC}/outreach/letter":
            items = request.url.params["items"]
            rid = request.url.params["request_id"]
            letter = f"Re: Aurelia {self.surname}. Please send: {items}. Reference {rid[:8]}"
            return httpx.Response(200, json={"letter": letter})
        if path == f"/v1/documents/{DOC}/outreach" and request.method == "POST":
            key = request.headers["idempotency-key"]
            replayed = key in self.keys
            self.keys.add(key)
            self.posted.append(json.loads(request.content))
            return httpx.Response(200, json={"request_id": key, "replayed": replayed})
        if path == "/fhir/R4/Patient":
            return httpx.Response(200, json=PATIENTS)
        return httpx.Response(404, json={"detail": {"reason": "not_found"}})


QUEUE_ITEM = {
    "document_id": str(DOC),
    "received_at": "2026-12-11T10:00:00Z",
    "state": "READY_FOR_REVIEW",
    "priority": "urgent",
    "sla_status": "due_soon",
    "patient_name": "Aurelia Quillfeather",
    "source": "webhook",
}
DETAIL = {
    "document_id": str(DOC),
    "state": "READY_FOR_REVIEW",
    "priority": "urgent",
    "segments": [
        {
            "segment_no": 1,
            "fields": [
                {
                    "path": "patient.family_name",
                    "value": "Quillfeather",
                    "confidence": 0.98,
                    "highlight": False,
                    "edited": False,
                    "check": {"status": "valid", "code": None},
                    "evidence": [{"page": 1, "bbox": [0, 0, 1, 1], "raw_text": "QUILLFEATHER"}],
                    "model_value": "Quillfeather",
                }
            ],
            "match": {"decision": "new", "candidates": []},
        }
    ],
}
OUTREACH = {
    "segments": [{"segment_no": 1, "items": [{"item": "insurance"}, {"item": "clinical_notes"}]}]
}
PATIENTS = {
    "resourceType": "Bundle",
    "entry": [
        {
            "resource": {
                "resourceType": "Patient",
                "id": "pat-1",
                "name": [{"given": ["Aurelia"], "family": "Quillfeather"}],
                "birthDate": "1961-04-02",
                "gender": "female",
                "address": [{"line": ["1 Synthetic Way"]}],
                "telecom": [{"value": "555-0100"}],
            }
        }
    ],
}


def make(
    token: str | None = COORDINATOR, *, secret: str = SECRET, now: list[float] | None = None
) -> tuple[Any, FakeBackend]:
    fake = FakeBackend()
    backend = Backend(
        api_url="http://api.test",
        fhir_url="http://fhir.test/fhir/R4",
        transport=httpx.MockTransport(fake.handle),
    )
    settings = McpSettings(approval_secret=SecretStr(secret), web_url="http://app.test")
    clock = now or [1_000_000.0]
    server = build_server(
        settings, backend=backend, token_provider=lambda: token, clock=lambda: clock[0]
    )
    return server, fake


Elicit = Any  # the SDK's ElicitationFnT protocol


def call(
    server: Any,
    tool: str,
    args: dict[str, Any],
    *,
    elicit: Elicit | None = None,
    mode: Any = "auto",
) -> CallToolResult:
    async def go() -> CallToolResult:
        async with Client(server, elicitation_callback=elicit, mode=mode) as client:
            return await client.call_tool(tool, args)

    return asyncio.run(go())


def data(result: CallToolResult) -> dict[str, Any]:
    assert not result.is_error, result.content
    content: dict[str, Any] | None = result.structured_content
    assert content is not None
    return content


def error_text(result: CallToolResult) -> str:
    assert result.is_error
    return " ".join(getattr(c, "text", "") for c in result.content)


def test_tools_and_annotations() -> None:
    server, _ = make()

    async def go() -> list[Any]:
        async with Client(server) as client:
            return (await client.list_tools()).tools

    tools = {t.name: t for t in asyncio.run(go())}
    assert set(tools) == {
        "ping",
        "list_review_queue",
        "get_referral_draft",
        "search_patient",
        "request_missing_info",
    }
    for name in ("list_review_queue", "get_referral_draft", "search_patient"):
        assert tools[name].annotations is not None
        assert tools[name].annotations.read_only_hint is True
    write = tools["request_missing_info"].annotations
    assert write is not None
    assert write.read_only_hint is False
    assert write.idempotent_hint is True


def test_queue_is_shaped_and_linked() -> None:
    server, fake = make()
    body = data(call(server, "list_review_queue", {"limit": 5, "priority": ["urgent"]}))
    (item,) = body["items"]
    assert item["review_url"] == f"http://app.test/documents/{DOC}"
    assert "source" not in item
    assert ("GET", "/v1/queue") in fake.calls


def test_referral_draft_has_values_but_no_ocr_text() -> None:
    server, _ = make()
    body = data(call(server, "get_referral_draft", {"document_id": str(DOC)}))
    (segment,) = body["segments"]
    field = segment["fields"]["patient.family_name"]
    assert field == {
        "value": "Quillfeather",
        "confidence": 0.98,
        "needs_check": False,
        "reason": None,
        "validation": "valid",
        "edited_by_reviewer": False,
    }
    assert segment["missing_information"] == ["insurance", "clinical_notes"]
    assert segment["patient_match"] == "new"
    assert "QUILLFEATHER" not in json.dumps(body)
    assert "bbox" not in json.dumps(body)


def test_patient_search_is_narrow_and_minimal() -> None:
    server, _ = make()
    too_broad = call(server, "search_patient", {"family": "Quillfeather"})
    assert "given name or a birth date" in error_text(too_broad)
    body = data(
        call(server, "search_patient", {"family": "Quillfeather", "birth_date": "1961-04-02"})
    )
    assert body["patients"] == [
        {
            "id": "pat-1",
            "name": "Aurelia Quillfeather",
            "birth_date": "1961-04-02",
            "gender": "female",
        }
    ]
    assert "Synthetic Way" not in json.dumps(body)


def test_permissions_come_from_the_callers_role() -> None:
    server, _ = make(ADMIN)
    refused = call(server, "list_review_queue", {})
    assert "needs queue:view" in error_text(refused)
    server, _ = make("tok-unknown")
    assert "expired or is not valid" in error_text(call(server, "list_review_queue", {}))
    server, _ = make(None)
    assert "Sign in" in error_text(call(server, "list_review_queue", {}))


def test_missing_info_needs_an_approval_token_then_records_once() -> None:
    server, fake = make()
    draft = data(call(server, "request_missing_info", {"document_id": str(DOC)}))
    assert draft["status"] == "approval_required"
    assert draft["items"] == ["insurance", "clinical_notes"]
    assert "insurance,clinical_notes" in draft["letter"]
    assert fake.posted == []  # preparing records nothing

    args = {"document_id": str(DOC), "approval_token": draft["approval_token"]}
    first = data(call(server, "request_missing_info", args))
    assert first["status"] == "recorded"
    assert first["replayed"] is False
    again = data(call(server, "request_missing_info", args))
    assert again["replayed"] is True
    assert again["request_id"] == first["request_id"]
    assert fake.posted[0]["letter"] == draft["letter"]
    assert fake.posted[0]["items"] == ["insurance", "clinical_notes"]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_person_confirms_when_the_client_can_ask(mode: str) -> None:
    """2026-07-28 connections answer through input_required; handshake ones through elicitation."""
    server, fake = make()
    draft = data(call(server, "request_missing_info", {"document_id": str(DOC)}))
    args = {"document_id": str(DOC), "approval_token": draft["approval_token"]}
    shown: list[str] = []

    async def decline(_: Any, params: ElicitRequestParams) -> ElicitResult:
        shown.append(params.message)
        return ElicitResult(action="decline")

    declined = call(server, "request_missing_info", args, elicit=decline, mode=mode)
    assert data(declined)["status"] == "cancelled"
    assert draft["letter"] in shown[0]
    assert fake.posted == []

    async def accept(_: Any, __: ElicitRequestParams) -> ElicitResult:
        return ElicitResult(action="accept", content={"approve": True})

    accepted = call(server, "request_missing_info", args, elicit=accept, mode=mode)
    assert data(accepted)["status"] == "recorded"
    assert len(fake.posted) == 1


def test_approval_tokens_are_bound_and_expire() -> None:
    clock = [1_000_000.0]
    server, fake = make(now=clock)
    draft = data(
        call(server, "request_missing_info", {"document_id": str(DOC), "items": ["insurance"]})
    )
    token = draft["approval_token"]

    other_items = {"document_id": str(DOC), "approval_token": token, "items": ["reason"]}
    assert "differ" in error_text(call(server, "request_missing_info", other_items))
    other_doc = {"document_id": str(uuid.uuid4()), "approval_token": token}
    assert "another user or document" in error_text(call(server, "request_missing_info", other_doc))
    forged = {"document_id": str(DOC), "approval_token": token[:-2] + "AA"}
    assert "refused" in error_text(call(server, "request_missing_info", forged))

    fake.surname = "Changed"  # a reviewer fixed a value: the letter is no longer the one approved
    changed = {"document_id": str(DOC), "approval_token": token}
    assert "changed since" in error_text(call(server, "request_missing_info", changed))
    fake.surname = "Quillfeather"

    clock[0] += 601
    expired = call(
        server, "request_missing_info", {"document_id": str(DOC), "approval_token": token}
    )
    assert "approval_expired" in error_text(expired)
    assert fake.posted == []


def test_another_users_token_cannot_be_used() -> None:
    server, _ = make()
    draft = data(call(server, "request_missing_info", {"document_id": str(DOC)}))
    ME["tok-colleague"] = {**ME[COORDINATOR], "practitioner": "Practitioner/p2"}
    try:
        colleague, fake = make("tok-colleague")
        args = {"document_id": str(DOC), "approval_token": draft["approval_token"]}
        assert "another user" in error_text(call(colleague, "request_missing_info", args))
        assert fake.posted == []
    finally:
        del ME["tok-colleague"]


def test_write_tools_are_off_without_a_secret() -> None:
    server, _ = make(secret="")
    result = call(server, "request_missing_info", {"document_id": str(DOC)})
    assert "turned off" in error_text(result)


def test_verifier_caches_by_token_and_refuses_bad_tokens() -> None:
    fake = FakeBackend()
    backend = Backend(
        api_url="http://api.test", fhir_url="http://f", transport=httpx.MockTransport(fake.handle)
    )
    clock = [0.0]
    verifier = ApiTokenVerifier(backend, ttl=30, clock=lambda: clock[0])

    async def go() -> None:
        good = await verifier.verify_token(COORDINATOR)
        assert good is not None
        assert good.subject == "Practitioner/p1"
        assert "outreach:request" in good.scopes
        await verifier.verify_token(COORDINATOR)
        assert await verifier.verify_token("tok-unknown") is None

    asyncio.run(go())
    assert fake.calls.count(("GET", "/v1/me")) == 2  # one per distinct token
    clock[0] = 31
    asyncio.run(verifier.verify_token(COORDINATOR))
    assert fake.calls.count(("GET", "/v1/me")) == 3


def test_unreachable_api_is_not_a_sign_in_failure() -> None:
    def down(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    backend = Backend(
        api_url="http://api.test", fhir_url="http://f", transport=httpx.MockTransport(down)
    )
    server = build_server(
        McpSettings(approval_secret=SecretStr(SECRET)),
        backend=backend,
        token_provider=lambda: COORDINATOR,
    )
    assert "backend_unavailable" in error_text(call(server, "list_review_queue", {}))


def test_ping() -> None:
    server, _ = make()
    assert data(call(server, "ping", {}))["status"] == "ok"


def test_logs_carry_no_patient_values() -> None:
    import io
    import logging

    from faxfhir_platform.logs import NOISY_LIBRARIES, configure_logging

    out = io.StringIO()
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    levels = {name: logging.getLogger(name).level for name in NOISY_LIBRARIES}
    try:
        configure_logging(service="mcp", stream=out)
        server, _ = make()
        args = {"family": "Quillfeather", "given": "Aurelia", "birth_date": "1961-04-02"}
        data(call(server, "search_patient", args))
        data(call(server, "request_missing_info", {"document_id": str(DOC)}))
    finally:
        root.handlers[:] = saved[0]
        root.setLevel(saved[1])
        for name, level in levels.items():
            logging.getLogger(name).setLevel(level)
    text = out.getvalue()
    assert '"tool": "search_patient"' in text
    for value in ("Quillfeather", "Aurelia", "1961-04-02", "Please send"):
        assert value not in text
