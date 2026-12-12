"""Prior auth packet routes (PRD F18, task 5.2).

    GET    /v1/documents/{id}/prior-auth                       checklists for referral
                                                               segments; parsed determinations
                                                               with link candidates
    PUT    /v1/documents/{id}/prior-auth/{segment}/link        link a determination segment
                                                               to a referral segment
    DELETE /v1/documents/{id}/prior-auth/{segment}/link        remove that link

All need ``document:review``. A link is an app-side note with an audit event; no
FHIR write. Responses carry PHI for authorized staff; nothing here logs it.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.auth import Principal, require
from faxfhir_core.rbac import Permission
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.prior_auth import link_determination, prior_auth_view, unlink_determination
from faxfhir_platform.review import ReviewError

router = APIRouter(prefix="/v1", tags=["prior-auth"])

CanReview = Annotated[Principal, Depends(require(Permission.DOCUMENT_REVIEW))]

_ERROR_STATUS = {"not_found": 404, "referral_not_found": 422, "self_link": 422}


class LinkBody(BaseModel):
    referral_document_id: uuid.UUID
    referral_segment_no: int = Field(ge=1)


def _factory(request: Request) -> sessionmaker[Session]:
    factory: sessionmaker[Session] | None = request.app.state.session_factory
    if factory is None:
        raise HTTPException(status_code=503, detail={"reason": "database_unavailable"})
    return factory


def _error(exc: ReviewError) -> HTTPException:
    return HTTPException(
        status_code=_ERROR_STATUS.get(exc.reason, 409), detail={"reason": exc.reason}
    )


@router.get("/documents/{document_id}/prior-auth")
def get_prior_auth(
    request: Request, document_id: uuid.UUID, principal: CanReview
) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            return prior_auth_view(session, document_id, now=dt.datetime.now(dt.UTC))
    except ReviewError as exc:
        raise _error(exc) from None


@router.put("/documents/{document_id}/prior-auth/{segment_no}/link")
def put_link(
    request: Request,
    document_id: uuid.UUID,
    segment_no: int,
    body: LinkBody,
    principal: CanReview,
) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            link = link_determination(
                session,
                document_id=document_id,
                segment_no=segment_no,
                referral_document_id=body.referral_document_id,
                referral_segment_no=body.referral_segment_no,
                actor=principal.actor,
                now=dt.datetime.now(dt.UTC),
            )
    except ReviewError as exc:
        raise _error(exc) from None
    return {"segment_no": segment_no, "link": link}


@router.delete("/documents/{document_id}/prior-auth/{segment_no}/link")
def delete_link(
    request: Request, document_id: uuid.UUID, segment_no: int, principal: CanReview
) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            unlink_determination(
                session,
                document_id=document_id,
                segment_no=segment_no,
                actor=principal.actor,
                now=dt.datetime.now(dt.UTC),
            )
    except ReviewError as exc:
        raise _error(exc) from None
    return {"segment_no": segment_no, "link": None}
