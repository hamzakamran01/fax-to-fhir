"""Review queue routes (PRD F8, task 3.2).

    GET  /v1/queue                          queue page with filters (queue:view)
    POST /v1/documents/{id}/claim           take a document to review (document:review)
    POST /v1/documents/{id}/assign          reassign or release (document:reassign)

Responses carry extracted display text for authorized staff; nothing here logs it.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.auth import Principal, require
from faxfhir_core.rbac import Permission
from faxfhir_core.routing import SlaStatus
from faxfhir_core.schemas import Priority
from faxfhir_core.state import DocumentState
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.review_queue import (
    MAX_PAGE_SIZE,
    QUEUE_STATES,
    Assigned,
    QueueError,
    QueueFilter,
    QueueItem,
    assign,
    claim,
    list_queue,
)
from faxfhir_platform.staff import InvalidPractitionerIdError

router = APIRouter(prefix="/v1", tags=["review"])

CanViewQueue = Annotated[Principal, Depends(require(Permission.QUEUE_VIEW))]
CanReview = Annotated[Principal, Depends(require(Permission.DOCUMENT_REVIEW))]
CanReassign = Annotated[Principal, Depends(require(Permission.DOCUMENT_REASSIGN))]

QueueState = Annotated[
    list[DocumentState] | None, Query(alias="state", description="queue states to include")
]

_ERROR_STATUS = {
    "not_found": 404,
    "not_in_queue": 409,
    "assigned_to_other": 409,
    "assignee_cannot_review": 422,
}


class AssignBody(BaseModel):
    practitioner_id: str | None = Field(
        default=None, description="Practitioner id to assign; null releases the document."
    )


def _factory(request: Request) -> sessionmaker[Session]:
    factory: sessionmaker[Session] | None = request.app.state.session_factory
    if factory is None:
        raise HTTPException(status_code=503, detail={"reason": "database_unavailable"})
    return factory


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _iso(value: dt.datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _item_body(item: QueueItem) -> dict[str, Any]:
    return {
        "document_id": str(item.document_id),
        "received_at": _iso(item.received_at),
        "source": item.source,
        "page_count": item.page_count,
        "state": item.state.value,
        "priority": item.priority.value,
        "sla_due_at": _iso(item.sla_due_at),
        "sla_status": item.sla_status.value if item.sla_status else None,
        "attention_reason": item.attention_reason,
        "reasons": list(item.reasons),
        "highlight_count": item.highlight_count,
        "assigned_to": item.assigned_to,
        "segment_count": item.segment_count,
        "patient_name": item.patient_name,
        "specialty": item.specialty,
    }


def _queue_error(exc: QueueError) -> HTTPException:
    return HTTPException(
        status_code=_ERROR_STATUS.get(exc.reason, 409), detail={"reason": exc.reason}
    )


@router.get("/queue")
def get_queue(
    request: Request,
    principal: CanViewQueue,
    state: QueueState = None,
    priority: Annotated[list[Priority] | None, Query()] = None,
    sla: Annotated[list[SlaStatus] | None, Query()] = None,
    assigned: Assigned = Assigned.ANY,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    states = frozenset(state or QUEUE_STATES)
    if not states <= frozenset(QUEUE_STATES):
        raise HTTPException(status_code=422, detail={"reason": "state_not_in_queue"})
    flt = QueueFilter(
        states=states,
        priorities=frozenset(priority or ()),
        sla=frozenset(sla or ()),
        assigned=assigned,
    )
    with session_scope(_factory(request)) as session:
        page = list_queue(
            session, flt, viewer=principal.practitioner_id, now=_now(), limit=limit, offset=offset
        )
    return {
        "items": [_item_body(i) for i in page.items],
        "total": page.total,
        "counts": page.counts,
        "limit": limit,
        "offset": offset,
    }


@router.post("/documents/{document_id}/claim")
def post_claim(request: Request, document_id: uuid.UUID, principal: CanReview) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            changed = claim(
                session, document_id, practitioner_id=principal.practitioner_id, now=_now()
            )
    except QueueError as exc:
        raise _queue_error(exc) from None
    return {"assigned_to": principal.practitioner_id, "changed": changed}


@router.post("/documents/{document_id}/assign")
def post_assign(
    request: Request, document_id: uuid.UUID, body: AssignBody, principal: CanReassign
) -> dict[str, Any]:
    assignee = body.practitioner_id.removeprefix("Practitioner/") if body.practitioner_id else None
    try:
        with session_scope(_factory(request)) as session:
            changed = assign(
                session, document_id, assignee=assignee, actor=principal.actor, now=_now()
            )
    except QueueError as exc:
        raise _queue_error(exc) from None
    except InvalidPractitionerIdError:
        raise HTTPException(status_code=422, detail={"reason": "invalid_practitioner"}) from None
    return {"assigned_to": assignee, "changed": changed}
