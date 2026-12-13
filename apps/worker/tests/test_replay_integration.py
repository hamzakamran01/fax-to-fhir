"""Dead-letter replay (threat model R4) against a real Postgres.

Dead jobs are produced the way production produces them: claim, fail on the
last attempt, dead-letter the document with the runner's own function.
"""

from __future__ import annotations

import hashlib
import uuid

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from faxfhir_core.ids import uuid7
from faxfhir_core.state import DocumentState
from faxfhir_platform.audit import object_ref
from faxfhir_platform.db.models import AuditEvent, InboundDocument, Job
from faxfhir_platform.queue import FailOutcome, claim, enqueue, fail
from faxfhir_platform.replay import ReplayError, list_stuck, replay
from faxfhir_worker.runner import dead_letter_document

pytestmark = pytest.mark.integration

SUPERVISOR = "practitioner:supervisor-1"


def new_document(session: Session, state: DocumentState = DocumentState.RECEIVED) -> uuid.UUID:
    doc_id = uuid7()
    digest = hashlib.sha256(doc_id.bytes).hexdigest()
    session.add(
        InboundDocument(
            id=doc_id,
            source="upload",
            sha256=digest,
            storage_key=f"originals/{digest}.pdf",
            content_type="application/pdf",
            size_bytes=1,
            state=state.value,
        )
    )
    session.flush()
    return doc_id


def kill_job(session: Session, doc: uuid.UUID, stage: str) -> uuid.UUID:
    """Run a stage job out of attempts and dead-letter its document, as the runner does."""
    job_id = enqueue(session, document_id=doc, stage=stage, stage_version="1", max_attempts=1)
    assert job_id is not None
    claimed = claim(session, worker_id="worker-test", stages=[stage])
    assert claimed is not None
    assert claimed.id == job_id
    assert fail(session, claimed, error="TimeoutError") is FailOutcome.DEAD
    dead_letter_document(session, doc, actor="worker")
    return job_id


def state_of(session: Session, doc: uuid.UUID) -> str:
    session.expire_all()
    return session.execute(
        select(InboundDocument.state).where(InboundDocument.id == doc)
    ).scalar_one()


def test_replay_returns_a_dead_letter_to_its_stage(db_session: Session) -> None:
    doc = new_document(db_session)
    job_id = kill_job(db_session, doc, "prepare")
    assert state_of(db_session, doc) == DocumentState.DEAD_LETTER.value

    assert replay(db_session, doc, actor=SUPERVISOR) == ["prepare"]

    assert state_of(db_session, doc) == DocumentState.RECEIVED.value
    job = db_session.execute(select(Job).where(Job.id == job_id)).scalar_one()
    assert (job.state, job.attempts, job.last_error, job.finished_at) == ("queued", 0, None, None)
    # The worker can claim it again at once.
    again = claim(db_session, worker_id="worker-test", stages=["prepare"])
    assert again is not None
    assert again.id == job_id


def test_replay_is_audited(db_session: Session) -> None:
    doc = new_document(db_session)
    kill_job(db_session, doc, "prepare")
    replay(db_session, doc, actor=SUPERVISOR)

    events = db_session.execute(
        select(AuditEvent.actor, AuditEvent.action, AuditEvent.detail)
        .where(AuditEvent.object_ref == object_ref("inbound_document", doc))
        .order_by(AuditEvent.seq)
    ).all()
    actions = [(e.actor, e.action) for e in events]
    assert (SUPERVISOR, "pipeline.replay_requested") in actions
    requested = next(e.detail for e in events if e.action == "pipeline.replay_requested")
    assert requested == {
        "stage": "prepare",
        "count": 1,
        "from_state": "DEAD_LETTER",
        "to_state": "RECEIVED",
    }
    moved = [e.detail for e in events if e.action == "document.state_changed"][-1]
    assert moved["reason_code"] == "replay"


def test_second_replay_is_refused(db_session: Session) -> None:
    doc = new_document(db_session)
    kill_job(db_session, doc, "prepare")
    replay(db_session, doc, actor=SUPERVISOR)
    with pytest.raises(ReplayError) as err:
        replay(db_session, doc, actor=SUPERVISOR)
    assert err.value.reason == "not_dead"


def test_dead_match_job_is_replayed_without_a_state_change(db_session: Session) -> None:
    """VALIDATED has no DEAD_LETTER edge: a dead match job leaves the document there."""
    doc = new_document(db_session, DocumentState.VALIDATED)
    kill_job(db_session, doc, "match")
    assert state_of(db_session, doc) == DocumentState.VALIDATED.value
    assert [s.document_id for s in list_stuck(db_session)] == [doc]

    assert replay(db_session, doc, actor=SUPERVISOR) == ["match"]
    assert state_of(db_session, doc) == DocumentState.VALIDATED.value
    assert list_stuck(db_session) == []


def test_document_a_human_owns_is_not_replayed(db_session: Session) -> None:
    doc = new_document(db_session)
    kill_job(db_session, doc, "prepare")
    db_session.execute(
        update(InboundDocument)
        .where(InboundDocument.id == doc)
        .values(state=DocumentState.NEEDS_ATTENTION.value)
    )
    assert list_stuck(db_session) == []
    with pytest.raises(ReplayError) as err:
        replay(db_session, doc, actor=SUPERVISOR)
    assert err.value.reason == "not_replayable"


def test_unknown_or_healthy_documents(db_session: Session) -> None:
    with pytest.raises(ReplayError) as err:
        replay(db_session, uuid7(), actor=SUPERVISOR)
    assert err.value.reason == "not_found"

    healthy = new_document(db_session)
    enqueue(db_session, document_id=healthy, stage="prepare", stage_version="1")
    with pytest.raises(ReplayError) as err:
        replay(db_session, healthy, actor=SUPERVISOR)
    assert err.value.reason == "not_dead"


def test_list_stuck_shows_the_failed_stage(db_session: Session) -> None:
    doc = new_document(db_session)
    kill_job(db_session, doc, "prepare")
    [stuck] = list_stuck(db_session)
    assert (stuck.document_id, stuck.state, stuck.stage) == (doc, "DEAD_LETTER", "prepare")
    assert (stuck.attempts, stuck.last_error) == (1, "TimeoutError")
    assert stuck.failed_at is not None
