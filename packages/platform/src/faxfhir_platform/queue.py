"""Postgres job queue (docs/adr/0002-postgres-queue-and-transactional-outbox.md).

Lifecycle of a row in ``jobs``::

    queued --claim--> running --complete--> succeeded
                         |  \\--fail, retries left--> queued (run_after = now + backoff)
                         |   \\-fail, exhausted-----> dead
                         \\--lease expires (worker crashed)--> claimable again

Guarantees:

* **One stage run per key.** ``UNIQUE (document_id, stage, stage_version)``;
  :func:`enqueue` is ``ON CONFLICT DO NOTHING`` so enqueueing twice is a no-op.
* **No double claim.** :func:`claim` uses ``FOR UPDATE SKIP LOCKED`` and commits
  the lease before the handler runs.
* **Crash safety.** A worker that dies leaves a ``running`` row with an old
  ``locked_at``; once the lease expires another worker reclaims it. A reclaim
  counts as an attempt, so a job that crashes its worker every time still ends
  in ``dead`` instead of looping.
* **Fencing.** :func:`complete` and :func:`fail` only touch the row if this
  worker still holds the lease (``locked_by`` and ``attempts`` match). A slow
  worker whose lease was taken over cannot overwrite the new owner's result.

Error details: only the exception class name is stored (``last_error``).
Messages can embed field values, so they are never persisted or logged.
"""

from __future__ import annotations

import datetime as dt
import random
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import ColumnElement, and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from faxfhir_core.ids import uuid7
from faxfhir_core.retry import RetryPolicy
from faxfhir_platform.db.models import Job

DEFAULT_LEASE = dt.timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class ClaimedJob:
    """A job this worker holds a lease on. ``attempt`` is the fencing token."""

    id: uuid.UUID
    document_id: uuid.UUID
    stage: str
    stage_version: str
    attempt: int
    max_attempts: int
    worker_id: str


class FailOutcome(StrEnum):
    RETRY_SCHEDULED = "retry_scheduled"
    DEAD = "dead"
    LEASE_LOST = "lease_lost"


def enqueue(
    session: Session,
    *,
    document_id: uuid.UUID,
    stage: str,
    stage_version: str,
    max_attempts: int = 5,
    run_after: dt.datetime | None = None,
) -> uuid.UUID | None:
    """Enqueue a stage for a document. Returns the new job id, or None if it already existed."""
    values: dict[str, object] = {
        "id": uuid7(),
        "document_id": document_id,
        "stage": stage,
        "stage_version": stage_version,
        "max_attempts": max_attempts,
    }
    if run_after is not None:
        values["run_after"] = run_after
    stmt = (
        insert(Job)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["document_id", "stage", "stage_version"])
        .returning(Job.id)
    )
    return session.execute(stmt).scalar_one_or_none()


def claim(
    session: Session,
    *,
    worker_id: str,
    stages: Sequence[str] | None = None,
    lease: dt.timedelta = DEFAULT_LEASE,
) -> ClaimedJob | None:
    """Claim the next due job and take a lease on it. The caller must commit right after.

    Due means ``queued`` with ``run_after <= now()``, or ``running`` with a lease
    older than ``lease`` (its worker is presumed dead). Oldest ``run_after`` first.
    """
    now = func.now()
    due = or_(
        and_(Job.state == "queued", Job.run_after <= now),
        and_(
            Job.state == "running",
            Job.locked_at < now - lease,
            Job.attempts < Job.max_attempts,  # exhausted ones go to reap_expired
        ),
    )
    candidate = select(Job.id).where(due)
    if stages:
        candidate = candidate.where(Job.stage.in_(list(stages)))
    candidate = candidate.order_by(Job.run_after).limit(1).with_for_update(skip_locked=True)

    stmt = (
        update(Job)
        .where(Job.id == candidate.scalar_subquery())
        .values(
            state="running",
            locked_by=worker_id,
            locked_at=now,
            attempts=Job.attempts + 1,
            updated_at=now,
        )
        .returning(
            Job.id,
            Job.document_id,
            Job.stage,
            Job.stage_version,
            Job.attempts,
            Job.max_attempts,
        )
    )
    row = session.execute(stmt).first()
    if row is None:
        return None
    return ClaimedJob(
        id=row.id,
        document_id=row.document_id,
        stage=row.stage,
        stage_version=row.stage_version,
        attempt=row.attempts,
        max_attempts=row.max_attempts,
        worker_id=worker_id,
    )


def _held_by(job: ClaimedJob) -> ColumnElement[bool]:
    return and_(
        Job.id == job.id,
        Job.state == "running",
        Job.locked_by == job.worker_id,
        Job.attempts == job.attempt,
    )


def complete(session: Session, job: ClaimedJob) -> bool:
    """Mark the job succeeded. Returns False if the lease was lost (caller should roll back)."""
    now = func.now()
    result = session.execute(
        update(Job)
        .where(_held_by(job))
        .values(
            state="succeeded",
            locked_by=None,
            locked_at=None,
            last_error=None,
            finished_at=now,
            updated_at=now,
        )
        .returning(Job.id)
    )
    return result.first() is not None


def fail(
    session: Session,
    job: ClaimedJob,
    *,
    error: BaseException | str,
    policy: RetryPolicy | None = None,
    rng: random.Random | None = None,
) -> FailOutcome:
    """Record a failed attempt: schedule a retry with backoff, or dead-letter when exhausted."""
    error_class = error if isinstance(error, str) else type(error).__name__
    policy = policy or RetryPolicy(max_attempts=job.max_attempts)
    now = func.now()
    if job.attempt >= job.max_attempts or policy.exhausted(job.attempt):
        values: dict[str, object] = {
            "state": "dead",
            "finished_at": now,
        }
        outcome = FailOutcome.DEAD
    else:
        delay = dt.timedelta(seconds=policy.delay(job.attempt, rng))
        values = {"state": "queued", "run_after": now + delay}
        outcome = FailOutcome.RETRY_SCHEDULED
    values.update(locked_by=None, locked_at=None, last_error=error_class[:128], updated_at=now)
    result = session.execute(update(Job).where(_held_by(job)).values(**values).returning(Job.id))
    if result.first() is None:
        return FailOutcome.LEASE_LOST
    return outcome


def heartbeat(session: Session, job: ClaimedJob) -> bool:
    """Extend the lease of a long-running job. Returns False if the lease was lost."""
    result = session.execute(
        update(Job).where(_held_by(job)).values(locked_at=func.now()).returning(Job.id)
    )
    return result.first() is not None


def reap_expired(
    session: Session, *, lease: dt.timedelta = DEFAULT_LEASE
) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Dead-letter running jobs whose lease expired after their last allowed attempt.

    :func:`claim` never reclaims those (it would exceed ``max_attempts``), so this
    sweep moves them to ``dead``. Returns ``(job_id, document_id)`` pairs so the
    caller can move each document to DEAD_LETTER with an audit event.
    """
    now = func.now()
    rows = session.execute(
        update(Job)
        .where(
            Job.state == "running",
            Job.locked_at < now - lease,
            Job.attempts >= Job.max_attempts,
        )
        .values(
            state="dead",
            locked_by=None,
            locked_at=None,
            last_error="LeaseExpired",
            finished_at=now,
            updated_at=now,
        )
        .returning(Job.id, Job.document_id)
    ).all()
    return [(row.id, row.document_id) for row in rows]
