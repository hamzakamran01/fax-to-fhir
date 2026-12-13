"""Replay documents whose pipeline stage ran out of retries (threat model R4).

A stage job that fails ``max_attempts`` times ends ``dead``. If the document was
in a state that can dead-letter (RECEIVED to EXTRACTED) it moved to
``DEAD_LETTER``; a dead ``match`` or ``route`` job leaves it in ``VALIDATED``.
Either way nothing moves it on, and re-sending the same file is deduplicated by
its hash.

:func:`replay` is the supervisor's way out once the cause is fixed (a model
outage, a bad deploy). In one transaction it:

1. returns a ``DEAD_LETTER`` document to the state it left, read from the audit
   event that dead-lettered it (a legal edge in :mod:`faxfhir_core.state`);
2. puts its dead jobs back in the queue with fresh attempts;
3. records ``pipeline.replay_requested`` in the audit chain.

The stage then runs exactly as it did the first time: stages are idempotent and
check the document's state, and the result still goes through human review.
A second replay finds no dead job and is refused, so a double click is harmless.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from faxfhir_core.state import REPLAYABLE_STATES, DocumentState, is_allowed_transition
from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.models import AuditEvent, InboundDocument, Job
from faxfhir_platform.documents import transition

MAX_LISTED = 100


class ReplayError(Exception):
    """A replay that cannot be honored. ``reason`` is a stable code, safe to log."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class StuckDocument:
    document_id: uuid.UUID
    state: str
    received_at: dt.datetime
    stage: str
    attempts: int
    last_error: str | None
    failed_at: dt.datetime | None


def list_stuck(session: Session, *, limit: int = MAX_LISTED) -> list[StuckDocument]:
    """Documents with a dead stage job that nothing will move on, newest failure first."""
    rows = session.execute(
        select(
            InboundDocument.id,
            InboundDocument.state,
            InboundDocument.received_at,
            Job.stage,
            Job.attempts,
            Job.last_error,
            Job.finished_at,
        )
        .join(Job, Job.document_id == InboundDocument.id)
        .where(
            Job.state == "dead",
            or_(
                InboundDocument.state == DocumentState.DEAD_LETTER.value,
                InboundDocument.state.in_([s.value for s in REPLAYABLE_STATES]),
            ),
        )
        .order_by(Job.finished_at.desc().nulls_last())
        .limit(limit)
    ).all()
    return [
        StuckDocument(
            document_id=r.id,
            state=r.state,
            received_at=r.received_at,
            stage=r.stage,
            attempts=r.attempts,
            last_error=r.last_error,
            failed_at=r.finished_at,
        )
        for r in rows
    ]


def _state_before_dead_letter(session: Session, document_id: uuid.UUID) -> DocumentState:
    detail = session.execute(
        select(AuditEvent.detail)
        .where(
            AuditEvent.object_ref == object_ref("inbound_document", document_id),
            AuditEvent.action == "document.state_changed",
            AuditEvent.detail["to_state"].astext == DocumentState.DEAD_LETTER.value,
        )
        .order_by(AuditEvent.seq.desc())
        .limit(1)
    ).scalar_one_or_none()
    previous = (detail or {}).get("from_state")
    try:
        state = DocumentState(str(previous))
    except ValueError:
        raise ReplayError("no_prior_state") from None
    if not is_allowed_transition(DocumentState.DEAD_LETTER, state):
        raise ReplayError("no_prior_state")
    return state


def replay(session: Session, document_id: uuid.UUID, *, actor: str) -> list[str]:
    """Queue a stuck document's dead stage jobs again. Returns the stages requeued."""
    doc = session.execute(
        select(InboundDocument).where(InboundDocument.id == document_id).with_for_update()
    ).scalar_one_or_none()
    if doc is None:
        raise ReplayError("not_found")
    dead = (
        session.execute(
            select(Job)
            .where(Job.document_id == document_id, Job.state == "dead")
            .order_by(Job.created_at)
            .with_for_update()
        )
        .scalars()
        .all()
    )
    if not dead:
        raise ReplayError("not_dead")

    current = DocumentState(doc.state)
    resumed = current
    if current is DocumentState.DEAD_LETTER:
        resumed = _state_before_dead_letter(session, document_id)
        transition(
            session,
            document_id=document_id,
            current=current,
            target=resumed,
            expected_version=doc.state_version,
            actor=actor,
            reason_code="replay",
        )
    elif current not in REPLAYABLE_STATES:
        # A human already owns it (review, approval, write): replaying would race them.
        raise ReplayError("not_replayable")

    now = func.now()
    session.execute(
        update(Job)
        .where(Job.id.in_([j.id for j in dead]))
        .values(
            state="queued",
            attempts=0,
            run_after=now,
            locked_by=None,
            locked_at=None,
            last_error=None,
            finished_at=None,
            updated_at=now,
        )
    )
    stages = [j.stage for j in dead]
    record_event(
        session,
        actor=actor,
        action="pipeline.replay_requested",
        object_ref=object_ref("inbound_document", document_id),
        detail={
            "stage": ",".join(stages),
            "count": len(stages),
            "from_state": current.value,
            "to_state": resumed.value,
        },
    )
    return stages
