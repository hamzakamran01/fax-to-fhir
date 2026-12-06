"""Job queue: dedupe, claiming, retries, dead letter, lease expiry, fencing, concurrency."""

from __future__ import annotations

import datetime as dt
import hashlib
import random
import threading
import uuid

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_core.ids import uuid7
from faxfhir_core.retry import RetryPolicy
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import InboundDocument, Job
from faxfhir_platform.queue import (
    ClaimedJob,
    FailOutcome,
    claim,
    complete,
    enqueue,
    fail,
    heartbeat,
    reap_expired,
)

pytestmark = pytest.mark.integration


def new_document(session: Session) -> uuid.UUID:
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
    return doc_id


def job_row(session: Session, job_id: uuid.UUID) -> Job:
    session.expire_all()
    return session.execute(select(Job).where(Job.id == job_id)).scalar_one()


def age_lease(session: Session, job_id: uuid.UUID, minutes: int = 10) -> None:
    session.execute(
        update(Job)
        .where(Job.id == job_id)
        .values(locked_at=text(f"now() - interval '{minutes} minutes'"))
    )


def test_enqueue_is_idempotent(db_session: Session) -> None:
    doc = new_document(db_session)
    first = enqueue(db_session, document_id=doc, stage="prepare", stage_version="1")
    second = enqueue(db_session, document_id=doc, stage="prepare", stage_version="1")
    other = enqueue(db_session, document_id=doc, stage="prepare", stage_version="2")
    assert first is not None
    assert second is None
    assert other is not None


def test_claim_complete_happy_path(db_session: Session) -> None:
    doc = new_document(db_session)
    job_id = enqueue(db_session, document_id=doc, stage="prepare", stage_version="1")
    job = claim(db_session, worker_id="w1")
    assert job is not None
    assert (job.id, job.attempt, job.stage) == (job_id, 1, "prepare")
    assert claim(db_session, worker_id="w2") is None
    assert complete(db_session, job)
    row = job_row(db_session, job.id)
    assert (row.state, row.locked_by, row.finished_at is not None) == ("succeeded", None, True)


def test_claim_filters_by_stage_and_respects_run_after(db_session: Session) -> None:
    doc = new_document(db_session)
    later = dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)
    enqueue(db_session, document_id=doc, stage="ocr", stage_version="1", run_after=later)
    enqueue(db_session, document_id=doc, stage="prepare", stage_version="1")
    assert claim(db_session, worker_id="w", stages=["ocr"]) is None
    job = claim(db_session, worker_id="w", stages=["prepare", "ocr"])
    assert job is not None
    assert job.stage == "prepare"


def test_failure_schedules_backoff_then_dead_letters(db_session: Session) -> None:
    doc = new_document(db_session)
    enqueue(db_session, document_id=doc, stage="extract", stage_version="1", max_attempts=2)
    policy = RetryPolicy(max_attempts=2, base_seconds=30, cap_seconds=30)

    job = claim(db_session, worker_id="w")
    assert job is not None
    outcome = fail(db_session, job, error=TimeoutError("value inside"), policy=policy)
    assert outcome is FailOutcome.RETRY_SCHEDULED
    row = job_row(db_session, job.id)
    assert (row.state, row.last_error) == ("queued", "TimeoutError")
    assert claim(db_session, worker_id="w") is None  # backoff not elapsed

    db_session.execute(update(Job).values(run_after=text("now()")))
    job2 = claim(db_session, worker_id="w")
    assert job2 is not None
    assert job2.attempt == 2
    assert fail(db_session, job2, error="ValueError", policy=policy) is FailOutcome.DEAD
    assert job_row(db_session, job2.id).state == "dead"


def test_expired_lease_is_reclaimed_after_crash(db_session: Session) -> None:
    doc = new_document(db_session)
    enqueue(db_session, document_id=doc, stage="prepare", stage_version="1")
    crashed = claim(db_session, worker_id="crashed-worker")
    assert crashed is not None
    assert claim(db_session, worker_id="w2") is None  # lease still valid
    age_lease(db_session, crashed.id)
    rescued = claim(db_session, worker_id="w2")
    assert rescued is not None
    assert (rescued.id, rescued.attempt) == (crashed.id, 2)


def test_fencing_blocks_a_worker_that_lost_its_lease(db_session: Session) -> None:
    doc = new_document(db_session)
    enqueue(db_session, document_id=doc, stage="prepare", stage_version="1")
    slow = claim(db_session, worker_id="slow")
    assert slow is not None
    age_lease(db_session, slow.id)
    fast = claim(db_session, worker_id="fast")
    assert fast is not None
    assert not complete(db_session, slow)
    assert not heartbeat(db_session, slow)
    assert fail(db_session, slow, error="X") is FailOutcome.LEASE_LOST
    assert heartbeat(db_session, fast)
    assert complete(db_session, fast)


def test_job_that_always_crashes_is_reaped(db_session: Session) -> None:
    doc = new_document(db_session)
    enqueue(db_session, document_id=doc, stage="prepare", stage_version="1", max_attempts=2)
    for _ in range(2):
        job = claim(db_session, worker_id="doomed")
        assert job is not None
        age_lease(db_session, job.id)
    assert claim(db_session, worker_id="w") is None  # exhausted, not reclaimed
    reaped = reap_expired(db_session)
    assert reaped == [(job.id, doc)]
    row = job_row(db_session, job.id)
    assert (row.state, row.last_error) == ("dead", "LeaseExpired")


def test_concurrent_workers_never_claim_the_same_job(
    session_factory: sessionmaker[Session],
) -> None:
    with session_scope(session_factory) as session:
        for _ in range(40):
            doc = new_document(session)
            enqueue(session, document_id=doc, stage="prepare", stage_version="1")

    claimed: list[ClaimedJob] = []
    lock = threading.Lock()

    def worker(name: str) -> None:
        while True:
            with session_scope(session_factory) as session:
                job = claim(session, worker_id=name)
            if job is None:
                return
            with lock:
                claimed.append(job)
            with session_scope(session_factory) as session:
                assert complete(session, job)

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    ids = [job.id for job in claimed]
    assert len(ids) == 40
    assert len(set(ids)) == 40
    with session_scope(session_factory) as session:
        states = session.execute(select(Job.state)).scalars().all()
    assert set(states) == {"succeeded"}


def claim_then_crash(factory: sessionmaker[Session]) -> None:
    with session_scope(factory) as session:
        assert claim(session, worker_id="w") is not None
        raise RuntimeError("crash before commit")


def test_rolled_back_claim_leaves_job_queued(session_factory: sessionmaker[Session]) -> None:
    with session_scope(session_factory) as session:
        doc = new_document(session)
        enqueue(session, document_id=doc, stage="prepare", stage_version="1")
    with pytest.raises(RuntimeError):
        claim_then_crash(session_factory)
    with session_scope(session_factory) as session:
        job = claim(session, worker_id="w2", stages=["prepare"])
        assert job is not None
        assert job.attempt == 1


def test_jitter_uses_injected_rng(db_session: Session) -> None:
    doc = new_document(db_session)
    enqueue(db_session, document_id=doc, stage="prepare", stage_version="1")
    job = claim(db_session, worker_id="w")
    assert job is not None
    rng = random.Random(1)
    expected = RetryPolicy(base_seconds=100, cap_seconds=100).delay(1, random.Random(1))
    fail(db_session, job, error="X", policy=RetryPolicy(base_seconds=100, cap_seconds=100), rng=rng)
    gap = db_session.execute(
        select(Job.run_after - Job.updated_at).where(Job.id == job.id)
    ).scalar_one()
    assert abs(gap.total_seconds() - expected) < 0.01
