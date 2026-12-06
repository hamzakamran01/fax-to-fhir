"""Runner: success commits stage output atomically, failures retry, poison docs dead-letter."""

from __future__ import annotations

import hashlib
import threading
import uuid

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_core.ids import uuid7
from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import AuditEvent, InboundDocument, Job, SettingsFlag
from faxfhir_platform.queue import ClaimedJob, enqueue
from faxfhir_worker.main import loop
from faxfhir_worker.runner import Runner, RunResult

pytestmark = pytest.mark.integration


def seed(factory: sessionmaker[Session], *, max_attempts: int = 3) -> uuid.UUID:
    with session_scope(factory) as session:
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
            )
        )
        session.flush()
        enqueue(
            session,
            document_id=doc_id,
            stage="prepare",
            stage_version="1",
            max_attempts=max_attempts,
        )
    return doc_id


def marker_handler(session: Session, job: ClaimedJob) -> None:
    """Writes a visible side effect so tests can check atomicity."""
    session.add(SettingsFlag(key=f"ran:{job.id}", value=job.attempt, updated_by="test"))


def failing_handler(session: Session, job: ClaimedJob) -> None:
    marker_handler(session, job)
    raise ConnectionError("provider down")


def flags(factory: sessionmaker[Session]) -> list[str]:
    with session_scope(factory) as session:
        return list(
            session.execute(
                select(SettingsFlag.key).where(SettingsFlag.key.like("ran:%"))
            ).scalars()
        )


def test_idle_when_queue_empty(session_factory: sessionmaker[Session]) -> None:
    runner = Runner(session_factory, {"prepare": marker_handler}, worker_id="w")
    assert runner.run_once() is RunResult.IDLE


def test_success_commits_output_and_job_together(
    session_factory: sessionmaker[Session],
) -> None:
    seed(session_factory)
    runner = Runner(session_factory, {"prepare": marker_handler}, worker_id="w")
    assert runner.run_once() is RunResult.SUCCEEDED
    assert len(flags(session_factory)) == 1
    with session_scope(session_factory) as session:
        assert session.execute(select(Job.state)).scalar_one() == "succeeded"


def test_failure_rolls_back_output_and_schedules_retry(
    session_factory: sessionmaker[Session],
) -> None:
    seed(session_factory)
    runner = Runner(session_factory, {"prepare": failing_handler}, worker_id="w")
    assert runner.run_once() is RunResult.RETRY_SCHEDULED
    assert flags(session_factory) == []
    with session_scope(session_factory) as session:
        job = session.execute(select(Job)).scalar_one()
        assert (job.state, job.last_error) == ("queued", "ConnectionError")


def test_poison_document_is_dead_lettered_with_audit(
    session_factory: sessionmaker[Session],
) -> None:
    doc_id = seed(session_factory, max_attempts=2)
    runner = Runner(session_factory, {"prepare": failing_handler}, worker_id="w")
    assert runner.run_once() is RunResult.RETRY_SCHEDULED
    with session_scope(session_factory) as session:
        session.execute(update(Job).values(run_after=text("now()")))
    assert runner.run_once() is RunResult.DEAD
    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert doc.state == "DEAD_LETTER"
        event = session.execute(select(AuditEvent)).scalar_one()
        assert event.detail["to_state"] == "DEAD_LETTER"
        assert event.detail["reason_code"] == "job_dead"
        assert verify_chain(session).ok


def test_lease_taken_over_mid_handler_discards_work(
    session_factory: sessionmaker[Session],
) -> None:
    seed(session_factory)

    def hijacked(session: Session, job: ClaimedJob) -> None:
        marker_handler(session, job)
        with session_scope(session_factory) as other:
            other.execute(update(Job).values(locked_by="someone-else"))

    runner = Runner(session_factory, {"prepare": hijacked}, worker_id="w")
    assert runner.run_once() is RunResult.LEASE_LOST
    assert flags(session_factory) == []


def test_crashed_worker_jobs_are_reaped(session_factory: sessionmaker[Session]) -> None:
    doc_id = seed(session_factory, max_attempts=1)
    with session_scope(session_factory) as session:
        session.execute(
            update(Job).values(
                state="running",
                attempts=1,
                locked_by="dead-worker",
                locked_at=text("now() - interval '1 hour'"),
            )
        )
    runner = Runner(session_factory, {"prepare": marker_handler}, worker_id="w")
    assert runner.reap() == 1
    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert doc.state == "DEAD_LETTER"


def test_loop_drains_queue_and_stops(session_factory: sessionmaker[Session]) -> None:
    for _ in range(3):
        seed(session_factory)
    stop = threading.Event()
    seen: list[uuid.UUID] = []

    def counting(session: Session, job: ClaimedJob) -> None:
        seen.append(job.id)
        if len(seen) == 3:
            stop.set()

    loop(Runner(session_factory, {"prepare": counting}, worker_id="w"), stop)
    assert len(seen) == 3
