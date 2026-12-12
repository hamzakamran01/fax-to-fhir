"""Outbox relay (PRD F9, F10, ADR 0014): drain ``fhir_writes`` into the FHIR server.

One attempt, :meth:`WriteRelay.run_once`:

1. **Claim** (own transaction): the due row with the oldest ``next_attempt_at``,
   ``FOR UPDATE SKIP LOCKED``, also re-taking a ``sending`` row whose lease
   expired (its worker died mid-write). The attempt is counted and the document
   moves APPROVED or WRITE_FAILED to WRITING.
2. **Kill switch**: ``writes_paused`` is read again immediately before sending.
   When paused the lease is released and the attempt is given back.
3. **Send** the bundle, rebuilt deterministically from the approval snapshot.
   Every entry is conditional, so resending after a lost response or a crash
   creates nothing new and returns the same ids. The bundle is the only request
   that changes the FHIR server: the original fax is referenced in our own store,
   not uploaded as a Binary (ADR 0015).
4. **Record**: WRITTEN with resource ids, or a retry with backoff (429, 5xx,
   network), or WRITE_FAILED at once for a rejected bundle (other 4xx) and after
   the last attempt. A supervisor can retry a failed write.

A worker killed at any point leaves either a ``pending`` row or a ``sending``
row whose lease expires; the next claim resends the same bundle. The lease must
outlast the FHIR request timeout, so a taken-over write never overlaps the dead
worker's request still in flight. Proven by the crash tests (PLAN.md 3.7).

Logs carry ids, states, counts and error class names only.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import logging
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from opentelemetry.trace import StatusCode
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_core import __version__ as core_version
from faxfhir_core.extraction_draft import PROMPT_VERSION as EXTRACT_PROMPT_VERSION
from faxfhir_core.fhir_bundle import (
    BUNDLE_VERSION,
    ApprovalWrite,
    SegmentWrite,
    build_bundle,
    bundle_hash,
    original_document_url,
    staff_references_for,
)
from faxfhir_core.providers import FHIRWriteResult, ObjectStore
from faxfhir_core.retry import RetryPolicy
from faxfhir_core.review import PatientChoice
from faxfhir_core.schemas import SCHEMA_VERSION
from faxfhir_core.state import DocumentState
from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import FhirWrite, InboundDocument
from faxfhir_platform.documents import transition
from faxfhir_platform.fhir import FHIRError, FHIRUnavailableError
from faxfhir_platform.flags import writes_paused
from faxfhir_platform.telemetry import tracer

log = logging.getLogger("faxfhir.worker.relay")

ACTOR = "system:worker:fhir_write"
LEASE = dt.timedelta(minutes=5)
DEFAULT_PUBLIC_BASE_URL = "http://localhost:3100"
DEFAULT_POLICY = RetryPolicy(max_attempts=8, base_seconds=2.0, cap_seconds=300.0)


class FHIRWriter(Protocol):
    name: str

    def transact(self, *, bundle: dict[str, Any], idempotency_key: str) -> FHIRWriteResult: ...


class RelayResult(StrEnum):
    IDLE = "idle"
    PAUSED = "paused"
    WRITTEN = "written"
    RETRY_SCHEDULED = "retry_scheduled"
    FAILED = "failed"
    LEASE_LOST = "lease_lost"
    UNKNOWN = "unknown"
    """An SMS may or may not have gone out; parked for a person (confirmation relay)."""


@dataclass(frozen=True, slots=True)
class _Claim:
    key: uuid.UUID
    document_id: uuid.UUID
    attempt: int
    max_attempts: int


class _LeaseLostError(RuntimeError):
    pass


def _now(session: Session) -> dt.datetime:
    value: dt.datetime = session.execute(select(func.now())).scalar_one()
    return value


@dataclass
class WriteRelay:
    session_factory: sessionmaker[Session]
    fhir: FHIRWriter
    store: ObjectStore
    worker_id: str
    public_base_url: str = DEFAULT_PUBLIC_BASE_URL
    """Staff web origin; the DocumentReference links the original fax through it."""
    lease: dt.timedelta = LEASE
    """How long a ``sending`` row stays owned. Must exceed the FHIR request timeout."""
    policy: RetryPolicy = DEFAULT_POLICY
    pipeline_detail: dict[str, str] = field(
        default_factory=lambda: {
            "schema": SCHEMA_VERSION,
            "extract_prompt": EXTRACT_PROMPT_VERSION,
            "bundle": BUNDLE_VERSION,
        }
    )

    # ------------------------------------------------------------------ public

    def run_once(self) -> RelayResult:
        with session_scope(self.session_factory) as session:
            if writes_paused(session):
                return RelayResult.PAUSED
            claimed = self._claim(session)
        if claimed is None:
            return RelayResult.IDLE
        attributes: dict[str, str | int] = {
            "faxfhir.idempotency_key": str(claimed.key),
            "faxfhir.document_id": str(claimed.document_id),
            "faxfhir.attempt": claimed.attempt,
            "faxfhir.fhir_server": self.fhir.name,
            "faxfhir.bundle_version": BUNDLE_VERSION,
        }
        with tracer().start_as_current_span("fhir.write", attributes=attributes) as span:
            outcome = self._send(claimed)
            span.set_attribute("faxfhir.outcome", outcome.value)
            if outcome in (RelayResult.FAILED, RelayResult.RETRY_SCHEDULED):
                span.set_status(StatusCode.ERROR)
        return outcome

    def _send(self, claimed: _Claim) -> RelayResult:
        log.info(
            "write claimed",
            extra={
                "idempotency_key": str(claimed.key),
                "document_id": str(claimed.document_id),
                "attempt": claimed.attempt,
            },
        )
        try:
            approval = self._approval(claimed)
            with session_scope(self.session_factory) as session:
                if writes_paused(session):
                    self._release(session, claimed)
                    log.info("write paused", extra={"idempotency_key": str(claimed.key)})
                    return RelayResult.PAUSED
            bundle = build_bundle(approval)
            result = self.fhir.transact(bundle=bundle, idempotency_key=str(claimed.key))
            with session_scope(self.session_factory) as session:
                self._succeed(session, claimed, bundle, result)
        except _LeaseLostError:
            log.warning("write lease lost", extra={"idempotency_key": str(claimed.key)})
            return RelayResult.LEASE_LOST
        except Exception as exc:
            return self._fail(claimed, exc)
        log.info(
            "write succeeded",
            extra={
                "idempotency_key": str(claimed.key),
                "created_count": result.created_count,
                "existing_count": result.existing_count,
            },
        )
        return RelayResult.WRITTEN

    # ------------------------------------------------------------------ steps

    def _claim(self, session: Session) -> _Claim | None:
        now = _now(session)
        row = session.execute(
            select(FhirWrite)
            .where(
                or_(
                    (FhirWrite.state == "pending") & (FhirWrite.next_attempt_at <= now),
                    (FhirWrite.state == "sending") & (FhirWrite.locked_at < now - self.lease),
                )
            )
            .order_by(FhirWrite.next_attempt_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if row is None:
            return None
        doc = session.execute(
            select(InboundDocument).where(InboundDocument.id == row.document_id).with_for_update()
        ).scalar_one()
        if row.attempts >= row.max_attempts:
            # A worker died on the last attempt: nothing is left to try.
            self._mark_failed(session, row, doc, "LeaseExpired", now)
            return None
        row.state, row.locked_by, row.locked_at = "sending", self.worker_id, now
        row.attempts += 1
        row.updated_at = now
        if doc.state in (DocumentState.APPROVED.value, DocumentState.WRITE_FAILED.value):
            transition(
                session,
                document_id=doc.id,
                current=DocumentState(doc.state),
                target=DocumentState.WRITING,
                expected_version=doc.state_version,
                actor=ACTOR,
            )
        return _Claim(row.idempotency_key, row.document_id, row.attempts, row.max_attempts)

    def _held(self, session: Session, claimed: _Claim) -> FhirWrite:
        row = session.execute(
            select(FhirWrite).where(FhirWrite.idempotency_key == claimed.key).with_for_update()
        ).scalar_one()
        if row.state != "sending" or row.locked_by != self.worker_id:
            raise _LeaseLostError
        return row

    def _approval(self, claimed: _Claim) -> ApprovalWrite:
        with session_scope(self.session_factory) as session:
            row = self._held(session, claimed)
            doc = session.get(InboundDocument, claimed.document_id)
            assert doc is not None  # noqa: S101  (FK guarantees it)
            request = dict(row.request)
            meta = (doc.sha256, doc.content_type, doc.size_bytes, doc.storage_key, doc.received_at)
            approved_by, approved_at = row.approved_by, row.approved_at
        sha256, content_type, size_bytes, storage_key, received_at = meta
        original = self.store.get(key=storage_key)
        return ApprovalWrite(
            idempotency_key=claimed.key,
            approver_practitioner_id=approved_by,
            approved_at=approved_at,
            received_at=received_at,
            document_sha256=sha256,
            content_type=content_type,
            size_bytes=size_bytes,
            original_url=original_document_url(self.public_base_url, claimed.document_id),
            original_sha1_b64=base64.b64encode(hashlib.sha1(original).digest()).decode(),  # noqa: S324  (FHIR Attachment.hash is SHA-1)
            pipeline_version=core_version,
            pipeline_detail=self.pipeline_detail,
            staff_references=staff_references_for(self.fhir),
            segments=[
                SegmentWrite(
                    segment_no=int(s["segment_no"]),
                    values=s["values"],
                    patient=PatientChoice(existing_id=s.get("existing_patient_id")),
                    new_patient_uuid=uuid.UUID(s["new_patient_uuid"]),
                )
                for s in request["segments"]
            ],
        )

    def _release(self, session: Session, claimed: _Claim) -> None:
        row = self._held(session, claimed)
        row.state, row.locked_by, row.locked_at = "pending", None, None
        row.attempts = max(0, row.attempts - 1)
        row.updated_at = _now(session)

    def _succeed(
        self,
        session: Session,
        claimed: _Claim,
        bundle: dict[str, Any],
        result: FHIRWriteResult,
    ) -> None:
        row = self._held(session, claimed)
        now = _now(session)
        row.state, row.locked_by, row.locked_at = "written", None, None
        row.resource_ids = dict(result.resource_ids)
        row.created_count, row.existing_count = result.created_count, result.existing_count
        row.bundle_hash, row.bundle_version = bundle_hash(bundle), BUNDLE_VERSION
        row.fhir_server = self.fhir.name
        row.written_at = row.updated_at = now
        row.last_error = None
        doc = session.execute(
            select(InboundDocument)
            .where(InboundDocument.id == claimed.document_id)
            .with_for_update()
        ).scalar_one()
        transition(
            session,
            document_id=doc.id,
            current=DocumentState(doc.state),
            target=DocumentState.WRITTEN,
            expected_version=doc.state_version,
            actor=ACTOR,
        )
        record_event(
            session,
            actor=ACTOR,
            action="fhir.written",
            object_ref=object_ref("inbound_document", doc.id),
            payload={"resource_ids": dict(result.resource_ids)},
            detail={
                "idempotency_key": str(claimed.key),
                "resource_count": len(result.resource_ids),
                "count": result.created_count,
                "fhir_server": self.fhir.name,
            },
        )

    def _fail(self, claimed: _Claim, exc: Exception) -> RelayResult:
        error = type(exc).__name__
        permanent = isinstance(exc, (FHIRError, ValueError, KeyError)) and not isinstance(
            exc, FHIRUnavailableError
        )
        try:
            with session_scope(self.session_factory) as session:
                row = self._held(session, claimed)
                doc = session.execute(
                    select(InboundDocument)
                    .where(InboundDocument.id == claimed.document_id)
                    .with_for_update()
                ).scalar_one()
                now = _now(session)
                if (
                    permanent
                    or self.policy.exhausted(claimed.attempt)
                    or (claimed.attempt >= claimed.max_attempts)
                ):
                    self._mark_failed(session, row, doc, error, now)
                    outcome = RelayResult.FAILED
                else:
                    delay = dt.timedelta(seconds=self.policy.delay(claimed.attempt))
                    row.state, row.locked_by, row.locked_at = "pending", None, None
                    row.next_attempt_at = now + delay
                    row.last_error = error[:128]
                    row.updated_at = now
                    outcome = RelayResult.RETRY_SCHEDULED
        except _LeaseLostError:
            return RelayResult.LEASE_LOST
        log.warning(
            "write failed",
            extra={
                "idempotency_key": str(claimed.key),
                "attempt": claimed.attempt,
                "error_class": error,
                "outcome": outcome.value,
            },
        )
        return outcome

    @staticmethod
    def _mark_failed(
        session: Session, row: FhirWrite, doc: InboundDocument, error: str, now: dt.datetime
    ) -> None:
        row.state, row.locked_by, row.locked_at = "failed", None, None
        row.last_error = error[:128]
        row.updated_at = now
        if doc.state == DocumentState.WRITING.value:
            transition(
                session,
                document_id=doc.id,
                current=DocumentState.WRITING,
                target=DocumentState.WRITE_FAILED,
                expected_version=doc.state_version,
                actor=ACTOR,
                reason_code=error[:64],
            )
        record_event(
            session,
            actor=ACTOR,
            action="fhir.write_failed",
            object_ref=object_ref("inbound_document", doc.id),
            detail={"idempotency_key": str(row.idempotency_key), "error_class": error[:64]},
        )
