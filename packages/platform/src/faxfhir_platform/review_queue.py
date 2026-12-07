"""Review queue (PRD F8, task 3.2): listing, filters and assignment.

The queue holds documents in READY_FOR_REVIEW or NEEDS_ATTENTION, ordered by
priority (STAT, urgent, routine), then SLA due time, then arrival. A reviewer
claims a document to work on it; a supervisor can reassign or release it. Every
assignment change is an audit event naming who made it.

Queue rows carry a little extracted text (patient name, specialty) for the
reviewer's screen. They are returned to authorized staff only and never logged.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from sqlalchemy import ColumnElement, and_, case, func, or_, select
from sqlalchemy.orm import Session

from faxfhir_core.rbac import Permission, has_permission
from faxfhir_core.routing import DUE_SOON_WINDOW, PRIORITY_RANK, SlaStatus, sla_status
from faxfhir_core.schemas import Priority
from faxfhir_core.state import DocumentState
from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.models import Extraction, InboundDocument
from faxfhir_platform.staff import role_of

QUEUE_STATES: tuple[DocumentState, ...] = (
    DocumentState.NEEDS_ATTENTION,
    DocumentState.READY_FOR_REVIEW,
)
MAX_PAGE_SIZE = 200


class Assigned(StrEnum):
    ANY = "any"
    ME = "me"
    UNASSIGNED = "unassigned"


@dataclass(frozen=True, slots=True)
class QueueFilter:
    states: frozenset[DocumentState] = frozenset(QUEUE_STATES)
    priorities: frozenset[Priority] = frozenset()
    """Empty means every priority."""
    sla: frozenset[SlaStatus] = frozenset()
    """Empty means every SLA status."""
    assigned: Assigned = Assigned.ANY


@dataclass(frozen=True, slots=True)
class QueueItem:
    document_id: uuid.UUID
    received_at: dt.datetime
    source: str
    page_count: int | None
    state: DocumentState
    priority: Priority
    sla_due_at: dt.datetime | None
    sla_status: SlaStatus | None
    attention_reason: str | None
    reasons: tuple[str, ...]
    highlight_count: int
    assigned_to: str | None
    segment_count: int
    patient_name: str | None
    specialty: str | None


@dataclass(frozen=True, slots=True)
class QueuePage:
    items: tuple[QueueItem, ...]
    total: int
    counts: dict[str, int] = field(default_factory=dict)
    """Documents per state in the whole queue, unfiltered, for the tab badges."""
    summary: dict[str, int] = field(default_factory=dict)
    """Whole-queue workload, unfiltered: overdue, due_soon, unassigned, mine."""


class QueueError(Exception):
    """An assignment request that cannot be honored. ``reason`` is a stable code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


_PRIORITY_ORDER = case(
    {p.value: rank for p, rank in PRIORITY_RANK.items()},
    value=InboundDocument.priority,
    else_=len(PRIORITY_RANK),
)


def _sla_condition(status: SlaStatus, now: dt.datetime) -> ColumnElement[bool]:
    due = InboundDocument.sla_due_at
    soon = now + DUE_SOON_WINDOW
    if status is SlaStatus.OVERDUE:
        return due <= now
    if status is SlaStatus.DUE_SOON:
        return and_(due > now, due <= soon)
    return due > soon


def _conditions(flt: QueueFilter, *, viewer: str, now: dt.datetime) -> list[ColumnElement[bool]]:
    states = flt.states & frozenset(QUEUE_STATES) or frozenset(QUEUE_STATES)
    conditions: list[ColumnElement[bool]] = [
        InboundDocument.state.in_(sorted(s.value for s in states))
    ]
    if flt.priorities:
        conditions.append(InboundDocument.priority.in_(sorted(p.value for p in flt.priorities)))
    if flt.sla:
        conditions.append(or_(*(_sla_condition(s, now) for s in sorted(flt.sla))))
    if flt.assigned is Assigned.ME:
        conditions.append(InboundDocument.assigned_to == viewer)
    elif flt.assigned is Assigned.UNASSIGNED:
        conditions.append(InboundDocument.assigned_to.is_(None))
    return conditions


def _text(result: dict[str, Any], section: str, name: str) -> str | None:
    value = ((result.get(section) or {}).get(name) or {}).get("value")
    return str(value) if value not in (None, "") else None


def _highlights(routing: dict[str, Any] | None) -> int:
    if not routing:
        return 0
    return sum(
        1
        for segment in routing.get("segments") or ()
        for f in segment.get("fields") or ()
        if f.get("highlight")
    )


def list_queue(
    session: Session,
    flt: QueueFilter,
    *,
    viewer: str,
    now: dt.datetime,
    limit: int = 50,
    offset: int = 0,
) -> QueuePage:
    """One page of the queue for ``viewer`` (a bare Practitioner id)."""
    limit = max(1, min(limit, MAX_PAGE_SIZE))
    conditions = _conditions(flt, viewer=viewer, now=now)
    total = session.execute(
        select(func.count()).select_from(InboundDocument).where(*conditions)
    ).scalar_one()
    docs = (
        session.execute(
            select(InboundDocument)
            .where(*conditions)
            .order_by(
                _PRIORITY_ORDER,
                InboundDocument.sla_due_at.asc().nulls_last(),
                InboundDocument.received_at,
                InboundDocument.id,
            )
            .limit(limit)
            .offset(max(0, offset))
        )
        .scalars()
        .all()
    )
    extractions = _first_extractions(session, [d.id for d in docs])
    counts: dict[str, int] = {
        state: int(n)
        for state, n in session.execute(
            select(InboundDocument.state, func.count())
            .where(InboundDocument.state.in_([s.value for s in QUEUE_STATES]))
            .group_by(InboundDocument.state)
        ).all()
    }
    in_queue = InboundDocument.state.in_([s.value for s in QUEUE_STATES])
    due = InboundDocument.sla_due_at
    row = session.execute(
        select(
            func.count().filter(due <= now),
            func.count().filter(and_(due > now, due <= now + DUE_SOON_WINDOW)),
            func.count().filter(InboundDocument.assigned_to.is_(None)),
            func.count().filter(InboundDocument.assigned_to == viewer),
        ).where(in_queue)
    ).one()
    summary = dict(zip(("overdue", "due_soon", "unassigned", "mine"), map(int, row), strict=True))
    items = []
    for doc in docs:
        segments, result = extractions.get(doc.id, (0, {}))
        given, family = (
            _text(result, "patient", "given_name"),
            _text(result, "patient", "family_name"),
        )
        name = " ".join(part for part in (given, family) if part) or None
        items.append(
            QueueItem(
                document_id=doc.id,
                received_at=doc.received_at,
                source=doc.source,
                page_count=doc.page_count,
                state=DocumentState(doc.state),
                priority=Priority(doc.priority),
                sla_due_at=doc.sla_due_at,
                sla_status=sla_status(doc.sla_due_at, now) if doc.sla_due_at else None,
                attention_reason=doc.attention_reason,
                reasons=tuple((doc.routing or {}).get("reasons") or ()),
                highlight_count=_highlights(doc.routing),
                assigned_to=doc.assigned_to,
                segment_count=segments,
                patient_name=name,
                specialty=_text(result, "referral", "specialty"),
            )
        )
    return QueuePage(
        items=tuple(items),
        total=int(total),
        counts={s.value: int(counts.get(s.value, 0)) for s in QUEUE_STATES},
        summary=summary,
    )


def _first_extractions(
    session: Session, document_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[int, dict[str, Any]]]:
    """Per document: number of extracted segments and the first segment's result."""
    if not document_ids:
        return {}
    rows = session.execute(
        select(Extraction.document_id, Extraction.segment_no, Extraction.result)
        .where(Extraction.document_id.in_(document_ids))
        .order_by(Extraction.document_id, Extraction.segment_no)
    ).all()
    found: dict[uuid.UUID, tuple[int, dict[str, Any]]] = {}
    for document_id, _segment_no, result in rows:
        count, first = found.get(document_id, (0, result))
        found[document_id] = (count + 1, first)
    return found


# --------------------------------------------------------------------------- assignment


def _locked_queue_document(session: Session, document_id: uuid.UUID) -> InboundDocument:
    doc = session.execute(
        select(InboundDocument).where(InboundDocument.id == document_id).with_for_update()
    ).scalar_one_or_none()
    if doc is None:
        raise QueueError("not_found")
    if doc.state not in {s.value for s in QUEUE_STATES}:
        raise QueueError("not_in_queue")
    return doc


def _set_assignee(
    session: Session, doc: InboundDocument, assignee: str | None, *, actor: str, now: dt.datetime
) -> None:
    doc.assigned_to = assignee
    doc.assigned_at = now if assignee else None
    doc.updated_at = now
    record_event(
        session,
        actor=actor,
        action="document.assigned" if assignee else "document.released",
        object_ref=object_ref("inbound_document", doc.id),
        detail={"assignee": assignee},
    )


def claim(
    session: Session, document_id: uuid.UUID, *, practitioner_id: str, now: dt.datetime
) -> bool:
    """Assign a queued document to its reviewer. False when it is already theirs."""
    doc = _locked_queue_document(session, document_id)
    if doc.assigned_to == practitioner_id:
        return False
    if doc.assigned_to is not None:
        raise QueueError("assigned_to_other")
    _set_assignee(session, doc, practitioner_id, actor=f"Practitioner/{practitioner_id}", now=now)
    return True


def assign(
    session: Session,
    document_id: uuid.UUID,
    *,
    assignee: str | None,
    actor: str,
    now: dt.datetime,
) -> bool:
    """Supervisor reassignment (``assignee`` None releases). False when nothing changes."""
    doc = _locked_queue_document(session, document_id)
    if assignee is not None and not has_permission(
        role_of(session, assignee), Permission.DOCUMENT_REVIEW
    ):
        raise QueueError("assignee_cannot_review")
    if doc.assigned_to == assignee:
        return False
    _set_assignee(session, doc, assignee, actor=actor, now=now)
    return True
