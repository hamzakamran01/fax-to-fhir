"""FaxToFHIR MCP server (F14, ADR 0019).

Least-privilege tools for staff using an MCP client (Claude Desktop, an IDE, any
agent that speaks MCP):

    list_review_queue     read   queue:view
    get_referral_draft    read   document:review
    search_patient        read   document:review   (Medplum, caller's own token)
    request_missing_info  write  outreach:request  (approval token + confirmation)

Rules:

- The server has no credentials of its own. Every call runs as the signed-in
  staff member: their Medplum token goes to the API (role checks, idempotency,
  audit) or to Medplum's FHIR search (its access policy).
- OAuth: over HTTP the server is a protected resource whose authorization server
  is Medplum. A token is accepted if the API accepts it; the caller's RBAC
  permissions are its scopes, and each tool requires one.
- No tool writes to the EHR. The one write tool records a missing-information
  request that staff still print and fax; it needs an approval token bound to
  the exact letter previewed, plus the person's confirmation when the client
  supports elicitation.
- Logs carry tool names, outcomes and counts, never arguments or results.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import logging
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal

import uvicorn
from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared.exceptions import NoBackChannelError
from mcp.types import (
    ElicitRequest,
    ElicitRequestFormParams,
    ElicitResult,
    InputRequiredResult,
    ToolAnnotations,
)
from pydantic import BaseModel, Field

from faxfhir_core import __version__ as core_version
from faxfhir_mcp import shape
from faxfhir_mcp.approval import Approval, ApprovalError, letter_digest, mint, verify
from faxfhir_mcp.backend import Backend, BackendError
from faxfhir_mcp.settings import McpSettings
from faxfhir_platform.logs import configure_logging

log = logging.getLogger("faxfhir.mcp")

VERSION = "0.1.0"
TOKEN_CACHE_SECONDS = 30.0
MAX_QUEUE = 50

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITE = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
)

TokenProvider = Callable[[], str | None]


@dataclass(frozen=True, slots=True)
class Caller:
    token: str
    subject: str
    permissions: frozenset[str]


class ApiTokenVerifier:
    """Accept a bearer token when the FaxToFHIR API does (``GET /v1/me``).

    One implementation of token checks (signature, issuer, client, staff role)
    lives in the API; this asks it, and caches the answer briefly by token hash
    so a burst of tool calls costs one check. Role changes apply within the
    cache window.
    """

    def __init__(
        self,
        backend: Backend,
        *,
        ttl: float = TOKEN_CACHE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._backend = backend
        self._ttl = ttl
        self._clock = clock
        self._cache: dict[str, tuple[float, Caller | None]] = {}

    async def caller(self, token: str) -> Caller | None:
        key = hashlib.sha256(token.encode()).hexdigest()
        now = self._clock()
        hit = self._cache.get(key)
        if hit is not None and hit[0] > now:
            return hit[1]
        try:
            me = await self._backend.me(token)
        except BackendError as exc:
            if exc.status >= 500:
                raise
            result = None
        else:
            result = Caller(
                token=token,
                subject=str(me["practitioner"]),
                permissions=frozenset(str(p) for p in me.get("permissions", [])),
            )
        self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
        self._cache[key] = (now + self._ttl, result)
        return result

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            found = await self.caller(token)
        except BackendError:
            return None
        if found is None:
            return None
        return AccessToken(
            token=token,
            client_id="faxfhir-staff",
            scopes=sorted(found.permissions),
            subject=found.subject,
        )


class Confirm(BaseModel):
    approve: bool = Field(description="Record this request for staff to fax")


CONFIRM_KEY = "confirm_outreach"


def _confirm_message(letter: str) -> str:
    return "Record this missing-information request for staff to fax?\n\n" + letter


def _accepted(answer: object) -> bool:
    if isinstance(answer, ElicitResult):
        return answer.action == "accept" and (answer.content or {}).get("approve") is True
    return False


async def _confirmation(ctx: Context, letter: str) -> bool | InputRequiredResult:
    """Ask the person to confirm, if the client can ask; ``True`` when it cannot.

    Handshake-era connections get an ``elicitation/create`` request. On 2026-07-28
    connections the server cannot call the client mid-request, so the tool returns
    an ``InputRequiredResult`` and the client retries with the answer.
    """
    capabilities = ctx.client_capabilities
    if capabilities is None or capabilities.elicitation is None:
        return True
    responses = ctx.input_responses
    if responses and CONFIRM_KEY in responses:
        return _accepted(responses[CONFIRM_KEY])
    try:
        answer = await ctx.elicit(_confirm_message(letter), Confirm)
    except NoBackChannelError:
        return InputRequiredResult(
            input_requests={
                CONFIRM_KEY: ElicitRequest(
                    params=ElicitRequestFormParams(
                        message=_confirm_message(letter),
                        requested_schema=Confirm.model_json_schema(),
                    )
                )
            }
        )
    return answer.action == "accept" and answer.data.approve


def _default_token(settings: McpSettings) -> TokenProvider:
    static = settings.access_token.get_secret_value() or None

    def provide() -> str | None:
        found = get_access_token()
        return found.token if found is not None else static

    return provide


def _tool_error(exc: BackendError) -> ToolError:
    messages = {
        401: "Your sign-in has expired or is not valid.",
        403: "Your role does not allow this.",
        404: "Not found.",
    }
    text = messages.get(exc.status, "The FaxToFHIR service refused the request.")
    return ToolError(f"{text} ({exc.reason})")


def build_server(
    settings: McpSettings,
    *,
    backend: Backend | None = None,
    token_provider: TokenProvider | None = None,
    http: bool = False,
    clock: Callable[[], float] = time.time,
) -> MCPServer:
    backend = backend or Backend(api_url=settings.api_url, fhir_url=settings.fhir_url)
    verifier = ApiTokenVerifier(backend)
    provide = token_provider or _default_token(settings)
    auth = (
        AuthSettings(
            issuer_url=settings.issuer_url,
            resource_server_url=settings.resource_url,
            validate_token_resource=False,
        )
        if http
        else None
    )
    server: MCPServer = MCPServer(
        name="faxfhir",
        title="FaxToFHIR",
        instructions=(
            "Referral intake tools for clinic staff. Read the review queue and referral drafts, "
            "search patients, and prepare missing-information requests. Nothing here writes to "
            "the EHR; a missing-information request needs the user's approval, and staff fax it."
        ),
        version=VERSION,
        token_verifier=verifier if http else None,
        auth=auth,
    )

    async def caller(tool: str, permission: str) -> Caller:
        token = provide()
        if not token:
            _log(tool, "unauthenticated")
            raise ToolError("Sign in to FaxToFHIR first (no access token).")
        try:
            found = await verifier.caller(token)
        except BackendError as exc:
            _log(tool, "backend_unavailable")
            raise _tool_error(exc) from None
        if found is None:
            _log(tool, "unauthenticated")
            raise ToolError("Your sign-in has expired or is not valid.")
        if permission not in found.permissions:
            _log(tool, "forbidden")
            raise ToolError(f"Your role does not allow this (needs {permission}).")
        return found

    @server.tool(description="Health check. Returns the server and core package versions.")
    def ping() -> dict[str, str]:
        return {"status": "ok", "version": VERSION, "core_version": core_version}

    @server.tool(
        description=(
            "List referrals waiting for review, most urgent first, with SLA status and a link "
            "to each in the review app."
        ),
        annotations=READ,
    )
    async def list_review_queue(
        limit: Annotated[int, Field(ge=1, le=MAX_QUEUE)] = 20,
        priority: list[Literal["stat", "urgent", "routine"]] | None = None,
        assigned: Literal["any", "me", "unassigned"] = "any",
    ) -> dict[str, Any]:
        who = await caller("list_review_queue", "queue:view")
        try:
            page = await backend.queue(
                who.token, limit=limit, priority=list(priority or []), assigned=assigned
            )
        except BackendError as exc:
            _log("list_review_queue", exc.reason)
            raise _tool_error(exc) from None
        items = [shape.queue_item(i, web_url=settings.web_url) for i in page.get("items", [])]
        _log("list_review_queue", "ok", count=len(items))
        return {"items": items, "total": page.get("total", len(items))}

    @server.tool(
        description=(
            "The extracted referral for one document: field values with confidence and "
            "validation status, what is missing, and the patient match decision. No OCR text."
        ),
        annotations=READ,
    )
    async def get_referral_draft(document_id: uuid.UUID) -> dict[str, Any]:
        who = await caller("get_referral_draft", "document:review")
        try:
            detail = await backend.document(who.token, document_id)
            outreach = await backend.outreach(who.token, document_id)
        except BackendError as exc:
            _log("get_referral_draft", exc.reason)
            raise _tool_error(exc) from None
        _log("get_referral_draft", "ok", count=len(detail.get("segments", [])))
        return shape.referral_draft(detail, outreach, web_url=settings.web_url)

    @server.tool(
        description=(
            "Search the EHR for patients by family name plus a given name or birth date "
            "(YYYY-MM-DD). Returns at most 10: id, name, birth date and gender only."
        ),
        annotations=READ,
    )
    async def search_patient(
        family: Annotated[str, Field(min_length=2, max_length=64)],
        given: Annotated[str | None, Field(min_length=1, max_length=64)] = None,
        birth_date: dt.date | None = None,
    ) -> dict[str, Any]:
        who = await caller("search_patient", "document:review")
        if given is None and birth_date is None:
            _log("search_patient", "too_broad")
            raise ToolError("Give a given name or a birth date as well as the family name.")
        params = {"family": family.strip()}
        if given:
            params["given"] = given.strip()
        if birth_date:
            params["birthdate"] = birth_date.isoformat()
        try:
            found = await backend.search_patients(who.token, params)
        except BackendError as exc:
            _log("search_patient", exc.reason)
            raise _tool_error(exc) from None
        patients = [shape.patient(p) for p in found]
        _log("search_patient", "ok", count=len(patients))
        return {"patients": patients, "count": len(patients)}

    @server.tool(
        description=(
            "Prepare, then record, a request to the referring office for missing information. "
            "Call first without approval_token: it returns the letter and an approval token. "
            "Show the letter to the user; only if they approve, call again with the same "
            "document_id and the approval_token. Staff then print and fax the letter."
        ),
        annotations=WRITE,
    )
    async def request_missing_info(
        document_id: uuid.UUID,
        ctx: Context,
        segment_no: Annotated[int, Field(ge=1)] = 1,
        items: list[str] | None = None,
        approval_token: str | None = None,
    ) -> dict[str, Any] | InputRequiredResult:
        who = await caller("request_missing_info", "outreach:request")
        key = settings.approval_key()
        if key is None:
            _log("request_missing_info", "not_configured")
            raise ToolError("Write tools are turned off on this server.")
        try:
            if approval_token is None:
                return await _prepare(who, key, document_id, segment_no, items)
            return await _commit(who, key, document_id, items, approval_token, ctx)
        except BackendError as exc:
            _log("request_missing_info", exc.reason)
            raise _tool_error(exc) from None

    async def _prepare(
        who: Caller,
        key: bytes,
        document_id: uuid.UUID,
        segment_no: int,
        items: list[str] | None,
    ) -> dict[str, Any]:
        if items is None:
            view = await backend.outreach(who.token, document_id)
            segment = next(
                (s for s in view.get("segments", []) if s.get("segment_no") == segment_no), None
            )
            if segment is None:
                raise ToolError("That referral has no such segment.")
            items = [i["item"] for i in segment.get("items", [])]
        if not items:
            _log("request_missing_info", "nothing_missing")
            return {"status": "nothing_missing", "document_id": str(document_id)}
        request_id = uuid.uuid4()
        letter = await backend.letter(
            who.token, document_id, segment_no=segment_no, items=items, request_id=request_id
        )
        expires = int(clock()) + settings.approval_ttl_seconds
        token = mint(
            Approval(
                subject=who.subject,
                document_id=document_id,
                segment_no=segment_no,
                items=tuple(items),
                letter_sha256=letter_digest(letter),
                request_id=request_id,
                expires_at=expires,
            ),
            key,
        )
        _log("request_missing_info", "approval_required", count=len(items))
        return {
            "status": "approval_required",
            "document_id": str(document_id),
            "segment_no": segment_no,
            "items": items,
            "letter": letter,
            "approval_token": token,
            "expires_at": dt.datetime.fromtimestamp(expires, dt.UTC).isoformat(),
            "next_step": (
                "Show this letter to the user. Only if they approve, call request_missing_info "
                "again with this document_id and approval_token."
            ),
        }

    async def _commit(
        who: Caller,
        key: bytes,
        document_id: uuid.UUID,
        items: list[str] | None,
        approval_token: str,
        ctx: Context,
    ) -> dict[str, Any] | InputRequiredResult:
        try:
            approval = verify(approval_token, key, now=int(clock()))
        except ApprovalError as exc:
            _log("request_missing_info", exc.code)
            raise ToolError(f"The approval token was refused ({exc.code}).") from None
        if approval.subject != who.subject or approval.document_id != document_id:
            _log("request_missing_info", "approval_mismatch")
            raise ToolError("The approval token is for another user or document.")
        if items is not None and tuple(items) != approval.items:
            _log("request_missing_info", "approval_mismatch")
            raise ToolError("The items differ from the ones approved. Prepare the request again.")
        items_list = list(approval.items)
        letter = await backend.letter(
            who.token,
            document_id,
            segment_no=approval.segment_no,
            items=items_list,
            request_id=approval.request_id,
        )
        if letter_digest(letter) != approval.letter_sha256:
            _log("request_missing_info", "draft_changed")
            raise ToolError(
                "The referral changed since the letter was prepared. Prepare the request again."
            )
        confirmed = await _confirmation(ctx, letter)
        if isinstance(confirmed, InputRequiredResult):
            _log("request_missing_info", "confirmation_required")
            return confirmed
        if not confirmed:
            _log("request_missing_info", "declined")
            return {"status": "cancelled", "document_id": str(document_id)}
        result = await backend.request_outreach(
            who.token,
            document_id,
            segment_no=approval.segment_no,
            items=items_list,
            letter=letter,
            request_id=approval.request_id,
        )
        _log("request_missing_info", "recorded", count=len(items_list))
        return {
            "status": "recorded",
            "request_id": str(approval.request_id),
            "replayed": bool(result.get("replayed")),
            "review_url": shape.review_url(settings.web_url, str(document_id)),
            "next_step": (
                "Staff print and fax the letter from the review app's Missing info tab. "
                "The EHR record (CommunicationRequest) is written in the background."
            ),
        }

    return server


def _log(tool: str, outcome: str, *, count: int | None = None) -> None:
    extra: dict[str, Any] = {"tool": tool, "outcome": outcome}
    if count is not None:
        extra["count"] = count
    log.info("mcp tool", extra=extra)


def run() -> None:
    parser = argparse.ArgumentParser(prog="faxfhir-mcp", description=__doc__.split("\n")[0])
    parser.add_argument(
        "--stdio",
        action="store_true",
        help="serve on stdio with FAXFHIR_MCP_ACCESS_TOKEN (local use); default is HTTP with OAuth",
    )
    args = parser.parse_args()
    settings = McpSettings()
    # On stdio, stdout carries the protocol, so logs go to stderr.
    configure_logging(
        service="mcp",
        level=settings.log_level,
        env=settings.env,
        stream=sys.stderr if args.stdio else sys.stdout,
    )
    if args.stdio:
        build_server(settings).run(transport="stdio")
        return
    app = build_server(settings, http=True).streamable_http_app(host=settings.host)
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
        log_config=None,  # keep the redacting handler
        access_log=False,  # tool calls are logged as our own events
    )


if __name__ == "__main__":
    run()
