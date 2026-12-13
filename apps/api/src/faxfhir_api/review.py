"""Review queue routes (PRD F8, task 3.2).

    GET  /v1/queue                          queue page with filters (queue:view)
    POST /v1/documents/{id}/claim           take a document to review (document:review)
    POST /v1/documents/{id}/assign          reassign or release (document:reassign)
    GET  /v1/documents/{id}                 evidence viewer data (document:review)
    GET  /v1/documents/{id}/pages/{n}/image page image, PNG (document:review)
    GET  /v1/documents/{id}/original        original fax as received (document:review);
                                            the written DocumentReference links here
    PUT  /v1/documents/{id}/segments/{s}/fields/{path}   inline edit (document:review)
    POST /v1/documents/{id}/approve         approve; Idempotency-Key header (document:approve)
    POST /v1/documents/{id}/reject          reject with a reason code (document:reject)
    POST /v1/documents/{id}/retry-write     resend a failed FHIR write (writes:pause)
    GET  /v1/writes                         kill switch state and write counts (queue:view)
    PUT  /v1/writes/paused                  pause or resume all FHIR writes (writes:pause)
    GET  /v1/writes/failed                  documents whose write failed (writes:pause)
    GET  /v1/pipeline/stuck                 documents whose stage ran out of retries
                                            (pipeline:replay)
    POST /v1/documents/{id}/replay          run the failed stage again (pipeline:replay)
    GET  /v1/staff                          reviewers, for reassignment (document:reassign)

Responses carry extracted display text for authorized staff; nothing here logs it.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.auth import Principal, require
from faxfhir_core.rbac import Permission, has_permission
from faxfhir_core.review import EditError, PatientChoice, RejectReason
from faxfhir_core.routing import SlaStatus
from faxfhir_core.schemas import Priority
from faxfhir_core.state import DocumentState
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import FhirWrite, InboundDocument
from faxfhir_platform.flags import WRITES_PAUSED, set_flag, writes_paused
from faxfhir_platform.replay import ReplayError, list_stuck, replay
from faxfhir_platform.review import (
    ReviewError,
    approve,
    edit_field,
    original_object,
    page_image_key,
    reject,
    retry_write,
    review_detail,
)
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
from faxfhir_platform.staff import InvalidPractitionerIdError, list_roles

router = APIRouter(prefix="/v1", tags=["review"])

CanViewQueue = Annotated[Principal, Depends(require(Permission.QUEUE_VIEW))]
CanReview = Annotated[Principal, Depends(require(Permission.DOCUMENT_REVIEW))]
CanReassign = Annotated[Principal, Depends(require(Permission.DOCUMENT_REASSIGN))]
CanApprove = Annotated[Principal, Depends(require(Permission.DOCUMENT_APPROVE))]
CanReject = Annotated[Principal, Depends(require(Permission.DOCUMENT_REJECT))]
CanOperateWrites = Annotated[Principal, Depends(require(Permission.WRITES_PAUSE))]
CanReplay = Annotated[Principal, Depends(require(Permission.PIPELINE_REPLAY))]

QueueState = Annotated[
    list[DocumentState] | None, Query(alias="state", description="queue states to include")
]

_ERROR_STATUS = {
    "not_found": 404,
    "segment_not_found": 404,
    "not_in_queue": 409,
    "assigned_to_other": 409,
    "already_approved": 409,
    "idempotency_key_reused": 409,
    "stale": 409,
    "not_failed": 409,
    "nothing_to_approve": 409,
    "assignee_cannot_review": 422,
    "approval_blocked": 422,
}


class EditBody(BaseModel):
    value: str | list[str] | None = Field(description="New value; null or blank clears it.")


class PatientDecision(BaseModel):
    segment_no: int = Field(ge=1)
    existing_id: str | None = Field(
        default=None, description="Matched FHIR Patient id; null writes a new patient."
    )


class ApproveBody(BaseModel):
    state_version: int = Field(ge=0, description="Version the reviewer saw (stale guard).")
    patients: list[PatientDecision] = Field(default_factory=list)


class RejectBody(BaseModel):
    state_version: int = Field(ge=0)
    reason: RejectReason


class PauseBody(BaseModel):
    paused: bool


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
        "summary": page.summary,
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


def _review_error(exc: ReviewError) -> HTTPException:
    detail: dict[str, Any] = {"reason": exc.reason}
    if exc.problems:
        detail["problems"] = exc.problems
    return HTTPException(status_code=_ERROR_STATUS.get(exc.reason, 409), detail=detail)


@router.get("/documents/{document_id}")
def get_document(request: Request, document_id: uuid.UUID, principal: CanReview) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            return review_detail(session, document_id)
    except ReviewError as exc:
        raise _review_error(exc) from None


@router.get("/documents/{document_id}/pages/{page_no}/image")
async def get_page_image(
    request: Request, document_id: uuid.UUID, page_no: int, principal: CanReview
) -> Response:
    store = request.app.state.store
    if store is None:
        raise HTTPException(status_code=503, detail={"reason": "storage_unavailable"})

    def load() -> bytes:
        with session_scope(_factory(request)) as session:
            key = page_image_key(session, document_id, page_no)
        data: bytes = store.get(key=key)
        return data

    try:
        png = await run_in_threadpool(load)
    except ReviewError as exc:
        raise _review_error(exc) from None
    return Response(
        content=png, media_type="image/png", headers={"Cache-Control": "private, no-store"}
    )


@router.get("/documents/{document_id}/original")
async def get_original(request: Request, document_id: uuid.UUID, principal: CanReview) -> Response:
    store = request.app.state.store
    if store is None:
        raise HTTPException(status_code=503, detail={"reason": "storage_unavailable"})

    def load() -> tuple[bytes, str]:
        with session_scope(_factory(request)) as session:
            key, content_type = original_object(session, document_id)
        data: bytes = store.get(key=key)
        return data, content_type

    try:
        data, content_type = await run_in_threadpool(load)
    except ReviewError as exc:
        raise _review_error(exc) from None
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": "inline",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.put("/documents/{document_id}/segments/{segment_no}/fields/{field_path}")
def put_field(
    request: Request,
    document_id: uuid.UUID,
    segment_no: int,
    field_path: str,
    body: EditBody,
    principal: CanReview,
) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            value, changed = edit_field(
                session,
                document_id,
                segment_no=segment_no,
                field_path=field_path,
                raw=body.value,
                editor_id=principal.practitioner_id,
                now=_now(),
            )
    except EditError as exc:
        raise HTTPException(status_code=422, detail={"reason": exc.code}) from None
    except ReviewError as exc:
        raise _review_error(exc) from None
    return {"field_path": field_path, "value": value, "changed": changed}


@router.post("/documents/{document_id}/approve")
def post_approve(
    request: Request,
    document_id: uuid.UUID,
    body: ApproveBody,
    principal: CanApprove,
    idempotency_key: Annotated[uuid.UUID, Header(alias="Idempotency-Key")],
) -> dict[str, Any]:
    choices = {p.segment_no: PatientChoice(existing_id=p.existing_id) for p in body.patients}
    try:
        with session_scope(_factory(request)) as session:
            result = approve(
                session,
                document_id,
                idempotency_key=idempotency_key,
                approver_id=principal.practitioner_id,
                expected_version=body.state_version,
                patient_choices=choices,
                now=_now(),
            )
    except ReviewError as exc:
        raise _review_error(exc) from None
    return {"idempotency_key": str(result.idempotency_key), "replayed": result.replayed}


@router.post("/documents/{document_id}/reject")
def post_reject(
    request: Request, document_id: uuid.UUID, body: RejectBody, principal: CanReject
) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            reject(
                session,
                document_id,
                reason=body.reason,
                reviewer_id=principal.practitioner_id,
                expected_version=body.state_version,
                now=_now(),
            )
    except ReviewError as exc:
        raise _review_error(exc) from None
    return {"state": "REJECTED", "reason": body.reason.value}


@router.post("/documents/{document_id}/retry-write")
def post_retry_write(
    request: Request, document_id: uuid.UUID, principal: CanOperateWrites
) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            retry_write(session, document_id, actor=principal.actor, now=_now())
    except ReviewError as exc:
        raise _review_error(exc) from None
    return {"state": "pending"}


@router.get("/writes")
def get_writes(request: Request, principal: CanViewQueue) -> dict[str, Any]:
    with session_scope(_factory(request)) as session:
        counts = dict(
            session.execute(select(FhirWrite.state, func.count()).group_by(FhirWrite.state)).all()
        )
        paused = writes_paused(session)
    return {
        "paused": paused,
        "counts": {s: int(counts.get(s, 0)) for s in ("pending", "sending", "written", "failed")},
    }


@router.put("/writes/paused")
def put_writes_paused(
    request: Request, body: PauseBody, principal: CanOperateWrites
) -> dict[str, Any]:
    with session_scope(_factory(request)) as session:
        set_flag(session, WRITES_PAUSED, body.paused, actor=principal.actor)
    return {"paused": body.paused}


@router.get("/writes/failed")
def get_failed_writes(request: Request, principal: CanOperateWrites) -> dict[str, Any]:
    with session_scope(_factory(request)) as session:
        rows = session.execute(
            select(FhirWrite, InboundDocument.received_at)
            .join(InboundDocument, InboundDocument.id == FhirWrite.document_id)
            .where(FhirWrite.state == "failed")
            .order_by(FhirWrite.updated_at.desc())
            .limit(100)
        ).all()
        items = [
            {
                "document_id": str(w.document_id),
                "idempotency_key": str(w.idempotency_key),
                "attempts": w.attempts,
                "last_error": w.last_error,
                "approved_at": _iso(w.approved_at),
                "received_at": _iso(received_at),
            }
            for w, received_at in rows
        ]
    return {"items": items}


@router.get("/pipeline/stuck")
def get_stuck_documents(request: Request, principal: CanReplay) -> dict[str, Any]:
    """Documents a dead stage job left behind. Ids, stage names and error classes only."""
    with session_scope(_factory(request)) as session:
        stuck = list_stuck(session)
    return {
        "items": [
            {
                "document_id": str(s.document_id),
                "state": s.state,
                "stage": s.stage,
                "attempts": s.attempts,
                "last_error": s.last_error,
                "failed_at": _iso(s.failed_at),
                "received_at": _iso(s.received_at),
            }
            for s in stuck
        ]
    }


@router.post("/documents/{document_id}/replay")
def post_replay(request: Request, document_id: uuid.UUID, principal: CanReplay) -> dict[str, Any]:
    try:
        with session_scope(_factory(request)) as session:
            stages = replay(session, document_id, actor=principal.actor)
    except ReplayError as exc:
        status = 404 if exc.reason == "not_found" else 409
        raise HTTPException(status_code=status, detail={"reason": exc.reason}) from None
    return {"requeued": stages}


@router.get("/staff")
def get_staff(request: Request, principal: CanReassign) -> dict[str, Any]:
    """Staff who can review (assignment targets). Ids and roles only; names live in Medplum."""
    with session_scope(_factory(request)) as session:
        rows = list_roles(session)
    return {
        "items": [
            {"practitioner_id": pid, "role": role.value}
            for pid, role in rows
            if has_permission(role, Permission.DOCUMENT_REVIEW)
        ]
    }
