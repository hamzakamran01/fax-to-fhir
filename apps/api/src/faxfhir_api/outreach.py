"""Missing-information outreach routes (PRD F13, task 4.1).

    GET  /v1/documents/{id}/outreach        missing items and draft letters per segment,
                                            plus requests made so far (document:review)
    GET  /v1/documents/{id}/outreach/letter draft letter for chosen items (document:review)
    POST /v1/documents/{id}/outreach        approve a request; Idempotency-Key header
                                            (outreach:request)
    POST /v1/outreach/{request_id}/sent     record that staff faxed the letter
                                            (outreach:request)

The draft carries a fresh ``request_id``; the client sends it back as the
Idempotency-Key, so the reference printed on the letter is the request's id.
Responses carry PHI for authorized staff; nothing here logs it.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.auth import Principal, require
from faxfhir_api.settings import Settings
from faxfhir_core.outreach import MAX_LETTER_LENGTH, ClinicContact
from faxfhir_core.rbac import Permission
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.outreach import letter_for, mark_sent, outreach_view, request_outreach
from faxfhir_platform.review import ReviewError

router = APIRouter(prefix="/v1", tags=["outreach"])

CanReview = Annotated[Principal, Depends(require(Permission.DOCUMENT_REVIEW))]
CanRequest = Annotated[Principal, Depends(require(Permission.OUTREACH_REQUEST))]

_ERROR_STATUS = {
    "not_found": 404,
    "segment_not_found": 404,
    "not_in_queue": 409,
    "assigned_to_other": 409,
    "idempotency_key_reused": 409,
    "invalid_request": 422,
}


class OutreachBody(BaseModel):
    segment_no: int = Field(ge=1)
    items: list[str] = Field(min_length=1, max_length=16)
    letter: str = Field(min_length=1, max_length=MAX_LETTER_LENGTH + 200)


def _factory(request: Request) -> sessionmaker[Session]:
    factory: sessionmaker[Session] | None = request.app.state.session_factory
    if factory is None:
        raise HTTPException(status_code=503, detail={"reason": "database_unavailable"})
    return factory


def _clinic(request: Request) -> ClinicContact:
    cfg: Settings = request.app.state.settings
    return ClinicContact(name=cfg.clinic_name, phone=cfg.clinic_phone, fax=cfg.clinic_fax)


def _error(exc: ReviewError) -> HTTPException:
    detail: dict[str, Any] = {"reason": exc.reason}
    if exc.problems:
        detail["problems"] = exc.problems
    return HTTPException(status_code=_ERROR_STATUS.get(exc.reason, 409), detail=detail)


@router.get("/documents/{document_id}/outreach")
def get_outreach(request: Request, document_id: uuid.UUID, principal: CanReview) -> dict[str, Any]:
    now = dt.datetime.now(dt.UTC)
    try:
        with session_scope(_factory(request)) as session:
            return outreach_view(
                session,
                document_id,
                clinic=_clinic(request),
                today=now.date(),
                request_id=uuid.uuid4(),
            )
    except ReviewError as exc:
        raise _error(exc) from None


@router.get("/documents/{document_id}/outreach/letter")
def get_outreach_letter(
    request: Request,
    document_id: uuid.UUID,
    principal: CanReview,
    segment_no: Annotated[int, Query(ge=1)],
    items: Annotated[str, Query(min_length=1, max_length=256)],
    request_id: Annotated[uuid.UUID, Query()],
) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            letter = letter_for(
                session,
                document_id,
                segment_no=segment_no,
                items=[i.strip() for i in items.split(",") if i.strip()],
                clinic=_clinic(request),
                today=dt.datetime.now(dt.UTC).date(),
                request_id=request_id,
            )
    except ReviewError as exc:
        raise _error(exc) from None
    return {"letter": letter}


@router.post("/documents/{document_id}/outreach")
def post_outreach(
    request: Request,
    document_id: uuid.UUID,
    body: OutreachBody,
    principal: CanRequest,
    idempotency_key: Annotated[uuid.UUID, Header(alias="Idempotency-Key")],
) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            result = request_outreach(
                session,
                document_id,
                request_id=idempotency_key,
                segment_no=body.segment_no,
                items=body.items,
                letter=body.letter,
                actor_id=principal.practitioner_id,
                now=dt.datetime.now(dt.UTC),
            )
    except ReviewError as exc:
        raise _error(exc) from None
    return {"request_id": str(result.request_id), "replayed": result.replayed}


@router.post("/outreach/{request_id}/sent")
def post_outreach_sent(
    request: Request, request_id: uuid.UUID, principal: CanRequest
) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            changed = mark_sent(
                session,
                request_id,
                actor_id=principal.practitioner_id,
                now=dt.datetime.now(dt.UTC),
            )
    except ReviewError as exc:
        raise _error(exc) from None
    return {"request_id": str(request_id), "changed": changed}
