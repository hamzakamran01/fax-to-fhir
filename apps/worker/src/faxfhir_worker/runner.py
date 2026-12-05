"""Job runner: claim a job, run its stage handler, record the outcome.

Transaction layout (why each step commits where it does):

1. **Claim** commits on its own, so the lease is visible to other workers
   before any slow work starts.
2. **Handler + complete** share one transaction. Stage outputs and the
   ``succeeded`` mark commit together or not at all; if the worker dies in
   between, nothing is committed and the job is retried after the lease expires.
   Handlers must therefore be idempotent (upserts keyed by document, stage and
   content hash), which every stage is by design (docs/adr/0007).
3. **Failure** is recorded in a fresh transaction after the handler's work was
   rolled back. When the job is dead-lettered the document moves to
   ``DEAD_LETTER`` with an audit event in that same transaction.

Logging: ids, stage names, attempt numbers and exception class names only.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_core.state import TERMINAL_STATES, DocumentState
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import InboundDocument
from faxfhir_platform.documents import StaleStateError, transition
from faxfhir_platform.queue import ClaimedJob, FailOutcome, claim, complete, fail, reap_expired

log = logging.getLogger("faxfhir.worker.runner")

Handler = Callable[[Session, ClaimedJob], None]
"""A stage handler. Runs inside the transaction that marks the job succeeded."""


class RunResult(StrEnum):
    IDLE = "idle"
    SUCCEEDED = "succeeded"
    RETRY_SCHEDULED = "retry_scheduled"
    DEAD = "dead"
    LEASE_LOST = "lease_lost"


class LeaseLostError(RuntimeError):
    """The lease was taken over while the handler ran; its work is rolled back."""


@dataclass(frozen=True, slots=True)
class Runner:
    session_factory: sessionmaker[Session]
    handlers: Mapping[str, Handler]
    worker_id: str
    actor: str = "system:worker"

    def run_once(self) -> RunResult:
        """Process at most one job. Returns what happened, for loops and tests."""
        with session_scope(self.session_factory) as session:
            job = claim(session, worker_id=self.worker_id, stages=list(self.handlers))
        if job is None:
            return RunResult.IDLE

        log.info(
            "job claimed",
            extra={"job_id": str(job.id), "stage": job.stage, "attempt": job.attempt},
        )
        try:
            with session_scope(self.session_factory) as session:
                self.handlers[job.stage](session, job)
                if not complete(session, job):
                    raise LeaseLostError
        except LeaseLostError:
            log.warning("job lease lost", extra={"job_id": str(job.id)})
            return RunResult.LEASE_LOST
        except Exception as exc:
            return self._record_failure(job, exc)

        log.info("job succeeded", extra={"job_id": str(job.id), "stage": job.stage})
        return RunResult.SUCCEEDED

    def _record_failure(self, job: ClaimedJob, exc: Exception) -> RunResult:
        with session_scope(self.session_factory) as session:
            outcome = fail(session, job, error=exc)
            if outcome is FailOutcome.DEAD:
                dead_letter_document(session, job.document_id, actor=self.actor)
        log.warning(
            "job failed",
            extra={
                "job_id": str(job.id),
                "stage": job.stage,
                "attempt": job.attempt,
                "error_class": type(exc).__name__,
                "outcome": outcome.value,
            },
        )
        return RunResult(outcome.value)

    def reap(self) -> int:
        """Dead-letter jobs whose workers kept crashing. Returns how many were reaped."""
        with session_scope(self.session_factory) as session:
            reaped = reap_expired(session)
            for _job_id, document_id in reaped:
                dead_letter_document(session, document_id, actor=self.actor)
        return len(reaped)


def dead_letter_document(session: Session, document_id: uuid.UUID, *, actor: str) -> bool:
    """Move a document to DEAD_LETTER if its current state allows it. Returns True if moved."""
    row = session.execute(
        select(InboundDocument.state, InboundDocument.state_version)
        .where(InboundDocument.id == document_id)
        .with_for_update()
    ).first()
    if row is None:
        return False
    current = DocumentState(row.state)
    if current in TERMINAL_STATES or current is DocumentState.DEAD_LETTER:
        return False
    try:
        transition(
            session,
            document_id=document_id,
            current=current,
            target=DocumentState.DEAD_LETTER,
            expected_version=row.state_version,
            actor=actor,
            reason_code="job_dead",
        )
    except (StaleStateError, ValueError):
        # States after extraction (review, writing) have no DEAD_LETTER edge: a human owns them.
        return False
    return True
