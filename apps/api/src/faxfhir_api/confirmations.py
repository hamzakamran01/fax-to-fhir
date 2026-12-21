"""Patient confirmation routes (PRD F19, task 5.3, ADR 0022).

    GET  /v1/documents/{id}/confirmations   eligibility per approved segment, the exact
                                            message, confirmations so far (document:review)
    POST /v1/documents/{id}/confirmations   approve an SMS; Idempotency-Key header
                                            (patient:confirm)
    POST /v1/confirmations/{id}/resolve     record what the provider console shows for
                                            an unknown send (patient:confirm)
    POST /v1/sms/twilio/inbound             Twilio reply webhook, signature checked; no
                                            staff token

The view carries a fresh ``confirmation_id`` that the client sends back as the
Idempotency-Key. Phone numbers are masked in responses; reply text is neither
stored nor logged.
"""

from __future__ import annotations

import datetime as dt
import urllib.parse
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.auth import Principal, require
from faxfhir_api.ratelimit import count_failure, refuse_repeat_failures
from faxfhir_api.settings import Settings
from faxfhir_core.confirmation import ClinicIdentity
from faxfhir_core.rbac import Permission
from faxfhir_platform.confirmations import (
    confirmation_view,
    record_reply,
    request_confirmation,
    resolve_unknown,
)
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.review import ReviewError
from faxfhir_platform.sms import verify_twilio_signature

router = APIRouter(prefix="/v1", tags=["confirmations"])

CanReview = Annotated[Principal, Depends(require(Permission.DOCUMENT_REVIEW))]
CanConfirm = Annotated[Principal, Depends(require(Permission.PATIENT_CONFIRM))]

_ERROR_STATUS = {
    "not_found": 404,
    "not_approved": 409,
    "idempotency_key_reused": 409,
    "already_requested": 409,
    "no_phone": 422,
    "invalid_phone": 422,
    "opted_out": 422,
}
EMPTY_TWIML = '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'
MAX_WEBHOOK_BYTES = 16_384


class ConfirmBody(BaseModel):
    segment_no: int = Field(ge=1)


class ResolveBody(BaseModel):
    delivered: bool


def _factory(request: Request) -> sessionmaker[Session]:
    factory: sessionmaker[Session] | None = request.app.state.session_factory
    if factory is None:
        raise HTTPException(status_code=503, detail={"reason": "database_unavailable"})
    return factory


def _settings(request: Request) -> Settings:
    cfg: Settings = request.app.state.settings
    return cfg


def _clinic(request: Request) -> ClinicIdentity:
    cfg = _settings(request)
    return ClinicIdentity(name=cfg.clinic_name, phone=cfg.clinic_phone)


def _error(exc: ReviewError) -> HTTPException:
    return HTTPException(
        status_code=_ERROR_STATUS.get(exc.reason, 409), detail={"reason": exc.reason}
    )


@router.get("/documents/{document_id}/confirmations")
def get_confirmations(
    request: Request, document_id: uuid.UUID, principal: CanReview
) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            return confirmation_view(
                session,
                document_id,
                clinic=_clinic(request),
                provider=_settings(request).sms_provider or None,
                confirmation_id=uuid.uuid4(),
            )
    except ReviewError as exc:
        raise _error(exc) from None


@router.post("/documents/{document_id}/confirmations")
def post_confirmation(
    request: Request,
    document_id: uuid.UUID,
    body: ConfirmBody,
    principal: CanConfirm,
    idempotency_key: Annotated[uuid.UUID, Header(alias="Idempotency-Key")],
) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            result = request_confirmation(
                session,
                document_id,
                confirmation_id=idempotency_key,
                segment_no=body.segment_no,
                clinic=_clinic(request),
                actor_id=principal.practitioner_id,
                now=dt.datetime.now(dt.UTC),
            )
    except ReviewError as exc:
        raise _error(exc) from None
    return {"confirmation_id": str(result.confirmation_id), "replayed": result.replayed}


@router.post("/confirmations/{confirmation_id}/resolve")
def post_resolve(
    request: Request, confirmation_id: uuid.UUID, body: ResolveBody, principal: CanConfirm
) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            changed = resolve_unknown(
                session,
                confirmation_id,
                delivered=body.delivered,
                actor_id=principal.practitioner_id,
                now=dt.datetime.now(dt.UTC),
            )
    except ReviewError as exc:
        raise _error(exc) from None
    return {"confirmation_id": str(confirmation_id), "changed": changed}


@router.post(
    "/sms/twilio/inbound",
    include_in_schema=False,
    dependencies=[Depends(refuse_repeat_failures)],
)
async def twilio_inbound(
    request: Request,
    signature: Annotated[str, Header(alias="X-Twilio-Signature")] = "",
) -> Response:
    cfg = _settings(request)
    token = cfg.twilio_auth_token.get_secret_value()
    if not (cfg.sms_webhook_url and token):
        raise HTTPException(status_code=404, detail={"reason": "not_configured"})
    raw = await request.body()
    if len(raw) > MAX_WEBHOOK_BYTES:
        raise HTTPException(status_code=413, detail={"reason": "too_large"})
    params = dict(urllib.parse.parse_qsl(raw.decode("utf-8", "replace"), keep_blank_values=True))
    if not verify_twilio_signature(token, cfg.sms_webhook_url, params, signature):
        count_failure(request)
        raise HTTPException(status_code=403, detail={"reason": "bad_signature"})
    with session_scope(_factory(request)) as session:
        record_reply(
            session,
            from_e164=params.get("From", ""),
            body=params.get("Body", ""),
            now=dt.datetime.now(dt.UTC),
        )
    return Response(content=EMPTY_TWIML, media_type="application/xml")
