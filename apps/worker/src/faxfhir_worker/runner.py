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

While a handler runs, a second thread renews the lease on its own connection, so a slow
stage is not started again by another worker. A handler that never returns loses the
lease after ``max_stage_time``, and the job is retried.

Every attempt, succeeded or not, also writes a ``stage_runs`` row (duration,
model tokens and cost, OCR pages) in the transaction that records its outcome,
and is one ``stage`` span (PRD F12).

Logging and tracing: ids, stage names, attempt numbers and exception class names only.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum

from opentelemetry.trace import Span, StatusCode
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_core.state import TERMINAL_STATES, DocumentState
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import InboundDocument
from faxfhir_platform.documents import StaleStateError, transition
from faxfhir_platform.metrics import record_stage_run
from faxfhir_platform.queue import (
    DEFAULT_LEASE,
    ClaimedJob,
    FailOutcome,
    claim,
    complete,
    fail,
    heartbeat,
    reap_expired,
)
from faxfhir_platform.telemetry import StageUsage, metered, tracer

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
    lease: dt.timedelta = DEFAULT_LEASE
    max_stage_time: dt.timedelta = dt.timedelta(minutes=30)

    def run_once(self) -> RunResult:
        """Process at most one job. Returns what happened, for loops and tests."""
        with session_scope(self.session_factory) as session:
            job = claim(
                session, worker_id=self.worker_id, stages=list(self.handlers), lease=self.lease
            )
        if job is None:
            return RunResult.IDLE

        log.info(
            "job claimed",
            extra={"job_id": str(job.id), "stage": job.stage, "attempt": job.attempt},
        )
        attributes: dict[str, str | int] = {
            "faxfhir.document_id": str(job.document_id),
            "faxfhir.job_id": str(job.id),
            "faxfhir.stage": job.stage,
            "faxfhir.stage_version": job.stage_version,
            "faxfhir.attempt": job.attempt,
        }
        started_at = dt.datetime.now(dt.UTC)
        clock = time.perf_counter()
        with (
            tracer().start_as_current_span("stage", attributes=attributes) as span,
            metered() as usage,
        ):
            try:
                with session_scope(self.session_factory) as session:
                    with self._lease_renewed(job):
                        self.handlers[job.stage](session, job)
                    if not complete(session, job):
                        raise LeaseLostError
                    record_stage_run(
                        session,
                        job,
                        outcome=RunResult.SUCCEEDED.value,
                        started_at=started_at,
                        duration_ms=_elapsed_ms(clock),
                        usage=usage,
                    )
                result = RunResult.SUCCEEDED
            except LeaseLostError:
                log.warning("job lease lost", extra={"job_id": str(job.id)})
                with session_scope(self.session_factory) as session:
                    record_stage_run(
                        session,
                        job,
                        outcome=RunResult.LEASE_LOST.value,
                        started_at=started_at,
                        duration_ms=_elapsed_ms(clock),
                        usage=usage,
                    )
                result = RunResult.LEASE_LOST
            except Exception as exc:
                result = self._record_failure(job, exc, usage, started_at, clock)
                span.set_attribute("error.type", type(exc).__name__)
                span.set_status(StatusCode.ERROR)
            _annotate(span, result, usage)

        if result is RunResult.SUCCEEDED:
            log.info("job succeeded", extra={"job_id": str(job.id), "stage": job.stage})
        return result

    @contextmanager
    def _lease_renewed(self, job: ClaimedJob) -> Iterator[None]:
        """Renew the lease from a second thread until the block ends."""
        done = threading.Event()
        give_up = time.monotonic() + self.max_stage_time.total_seconds()

        def renew() -> None:
            while not done.wait(self.lease.total_seconds() / 3) and time.monotonic() < give_up:
                try:
                    with session_scope(self.session_factory) as session:
                        if not heartbeat(session, job):
                            return  # taken over: complete() will notice and roll back
                except Exception as exc:  # the next beat tries again
                    log.warning(
                        "heartbeat failed",
                        extra={"job_id": str(job.id), "error_class": type(exc).__name__},
                    )

        thread = threading.Thread(target=renew, name="lease", daemon=True)
        thread.start()
        try:
            yield
        finally:
            done.set()
            thread.join()

    def _record_failure(
        self,
        job: ClaimedJob,
        exc: Exception,
        usage: StageUsage,
        started_at: dt.datetime,
        clock: float,
    ) -> RunResult:
        with session_scope(self.session_factory) as session:
            outcome = fail(session, job, error=exc)
            record_stage_run(
                session,
                job,
                outcome=outcome.value,
                started_at=started_at,
                duration_ms=_elapsed_ms(clock),
                usage=usage,
                error_class=type(exc).__name__,
            )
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
            reaped = reap_expired(session, lease=self.lease)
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


def _elapsed_ms(clock: float) -> int:
    return round((time.perf_counter() - clock) * 1000)


def _annotate(span: Span, result: RunResult, usage: StageUsage) -> None:
    span.set_attribute("faxfhir.outcome", result.value)
    span.set_attribute("gen_ai.usage.input_tokens", usage.input_tokens)
    span.set_attribute("gen_ai.usage.output_tokens", usage.output_tokens)
    span.set_attribute("faxfhir.ocr_pages", usage.ocr_pages)
    span.set_attribute("faxfhir.cost_usd", float(usage.cost_usd))
