"""Outreach relay (PRD F13, ADR 0018): drain ``outreach_requests`` into the FHIR server.

The same protocol as the approval relay (:mod:`faxfhir_worker.relay`, ADR 0014),
without document state changes, because a missing-information request does not
decide the referral:

1. **Claim** a due ``pending`` row, or a ``sending`` row whose lease expired,
   with ``FOR UPDATE SKIP LOCKED``; count the attempt.
2. **Kill switch**: ``writes_paused`` is read before the claim and again right
   before sending; when paused the attempt is given back.
3. **Send** the transaction rebuilt from the request snapshot. Every entry is a
   conditional create, so a resend after a lost response or a crash creates
   nothing new.
4. **Record** ``written`` with resource ids, a retry with backoff, or ``failed``
   (rejected bundle, or the last attempt).

Logs carry ids, states, counts and error class names only.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import logging
import uuid
from dataclasses import dataclass
from typing import Any

from opentelemetry.trace import StatusCode
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_core.fhir_bundle import bundle_hash, original_document_url, staff_references_for
from faxfhir_core.outreach import (
    OUTREACH_BUNDLE_VERSION,
    MissingItem,
    OutreachWrite,
    build_outreach_bundle,
)
from faxfhir_core.providers import FHIRWriteResult, ObjectStore
from faxfhir_core.retry import RetryPolicy
from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import InboundDocument, OutreachRequest
from faxfhir_platform.fhir import FHIRError, FHIRUnavailableError
from faxfhir_platform.flags import writes_paused
from faxfhir_platform.telemetry import tracer
from faxfhir_worker.relay import (
    DEFAULT_POLICY,
    DEFAULT_PUBLIC_BASE_URL,
    LEASE,
    FHIRWriter,
    RelayResult,
)

log = logging.getLogger("faxfhir.worker.outreach")

ACTOR = "system:worker:outreach_write"


@dataclass(frozen=True, slots=True)
class _Claim:
    request_id: uuid.UUID
    document_id: uuid.UUID
    attempt: int
    max_attempts: int


class _LeaseLostError(RuntimeError):
    pass


def _now(session: Session) -> dt.datetime:
    """The database clock, the one every lease and due time is compared with."""
    value: dt.datetime = session.execute(select(func.now())).scalar_one()
    return value


@dataclass
class OutreachRelay:
    session_factory: sessionmaker[Session]
    fhir: FHIRWriter
    store: ObjectStore
    worker_id: str
    public_base_url: str = DEFAULT_PUBLIC_BASE_URL
    lease: dt.timedelta = LEASE
    policy: RetryPolicy = DEFAULT_POLICY

    def run_once(self) -> RelayResult:
        with session_scope(self.session_factory) as session:
            if writes_paused(session):
                return RelayResult.PAUSED
            claimed = self._claim(session)
        if claimed is None:
            return RelayResult.IDLE
        attributes: dict[str, str | int] = {
            "faxfhir.idempotency_key": str(claimed.request_id),
            "faxfhir.document_id": str(claimed.document_id),
            "faxfhir.attempt": claimed.attempt,
            "faxfhir.fhir_server": self.fhir.name,
            "faxfhir.bundle_version": OUTREACH_BUNDLE_VERSION,
        }
        with tracer().start_as_current_span("fhir.outreach_write", attributes=attributes) as span:
            outcome = self._send(claimed)
            span.set_attribute("faxfhir.outcome", outcome.value)
            if outcome in (RelayResult.FAILED, RelayResult.RETRY_SCHEDULED):
                span.set_status(StatusCode.ERROR)
        return outcome

    def _send(self, claimed: _Claim) -> RelayResult:
        log.info(
            "outreach write claimed",
            extra={"idempotency_key": str(claimed.request_id), "attempt": claimed.attempt},
        )
        try:
            write = self._write(claimed)
            with session_scope(self.session_factory) as session:
                if writes_paused(session):
                    self._release(session, claimed)
                    return RelayResult.PAUSED
            bundle = build_outreach_bundle(write)
            result = self.fhir.transact(bundle=bundle, idempotency_key=str(claimed.request_id))
            with session_scope(self.session_factory) as session:
                self._succeed(session, claimed, bundle, result)
        except _LeaseLostError:
            log.warning("outreach lease lost", extra={"idempotency_key": str(claimed.request_id)})
            return RelayResult.LEASE_LOST
        except Exception as exc:
            return self._fail(claimed, exc)
        log.info(
            "outreach write succeeded",
            extra={
                "idempotency_key": str(claimed.request_id),
                "created_count": result.created_count,
                "existing_count": result.existing_count,
            },
        )
        return RelayResult.WRITTEN

    def _claim(self, session: Session) -> _Claim | None:
        now = _now(session)
        row = session.execute(
            select(OutreachRequest)
            .where(
                or_(
                    (OutreachRequest.state == "pending") & (OutreachRequest.next_attempt_at <= now),
                    (OutreachRequest.state == "sending")
                    & (OutreachRequest.locked_at < now - self.lease),
                )
            )
            .order_by(OutreachRequest.next_attempt_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if row is None:
            return None
        if row.attempts >= row.max_attempts:
            self._mark_failed(session, row, "LeaseExpired", now)
            return None
        row.state, row.locked_by, row.locked_at = "sending", self.worker_id, now
        row.attempts += 1
        row.updated_at = now
        return _Claim(row.id, row.document_id, row.attempts, row.max_attempts)

    def _held(self, session: Session, claimed: _Claim) -> OutreachRequest:
        row = session.execute(
            select(OutreachRequest)
            .where(OutreachRequest.id == claimed.request_id)
            .with_for_update()
        ).scalar_one()
        if row.state != "sending" or row.locked_by != self.worker_id:
            raise _LeaseLostError
        return row

    def _write(self, claimed: _Claim) -> OutreachWrite:
        with session_scope(self.session_factory) as session:
            row = self._held(session, claimed)
            doc = session.get(InboundDocument, claimed.document_id)
            assert doc is not None  # noqa: S101  (FK guarantees it)
            request = dict(row.request)
            items = [MissingItem(i) for i in row.items]
            requested_by, requested_at = row.requested_by, row.requested_at
            meta = (doc.sha256, doc.content_type, doc.size_bytes, doc.storage_key, doc.received_at)
        sha256, content_type, size_bytes, storage_key, received_at = meta
        original = self.store.get(key=storage_key)
        return OutreachWrite(
            request_id=claimed.request_id,
            requested_by=requested_by,
            requested_at=requested_at,
            values=request["values"],
            items=items,
            letter=request["letter"],
            document_sha256=sha256,
            received_at=received_at,
            content_type=content_type,
            size_bytes=size_bytes,
            original_url=original_document_url(self.public_base_url, claimed.document_id),
            original_sha1_b64=base64.b64encode(hashlib.sha1(original).digest()).decode(),  # noqa: S324  (FHIR Attachment.hash is SHA-1)
            staff_references=staff_references_for(self.fhir),
        )

    def _release(self, session: Session, claimed: _Claim) -> None:
        row = self._held(session, claimed)
        row.state, row.locked_by, row.locked_at = "pending", None, None
        row.attempts = max(0, row.attempts - 1)
        row.updated_at = _now(session)

    def _succeed(
        self, session: Session, claimed: _Claim, bundle: dict[str, Any], result: FHIRWriteResult
    ) -> None:
        row = self._held(session, claimed)
        now = _now(session)
        row.state, row.locked_by, row.locked_at = "written", None, None
        row.resource_ids = dict(result.resource_ids)
        row.bundle_hash, row.bundle_version = bundle_hash(bundle), OUTREACH_BUNDLE_VERSION
        row.fhir_server = self.fhir.name
        row.written_at = row.updated_at = now
        row.last_error = None
        record_event(
            session,
            actor=ACTOR,
            action="outreach.written",
            object_ref=object_ref("inbound_document", claimed.document_id),
            payload={"resource_ids": dict(result.resource_ids)},
            detail={
                "idempotency_key": str(claimed.request_id),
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
                now = _now(session)
                if (
                    permanent
                    or self.policy.exhausted(claimed.attempt)
                    or claimed.attempt >= claimed.max_attempts
                ):
                    self._mark_failed(session, row, error, now)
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
            "outreach write failed",
            extra={
                "idempotency_key": str(claimed.request_id),
                "attempt": claimed.attempt,
                "error_class": error,
                "outcome": outcome.value,
            },
        )
        return outcome

    @staticmethod
    def _mark_failed(session: Session, row: OutreachRequest, error: str, now: dt.datetime) -> None:
        row.state, row.locked_by, row.locked_at = "failed", None, None
        row.last_error = error[:128]
        row.updated_at = now
        record_event(
            session,
            actor=ACTOR,
            action="outreach.write_failed",
            object_ref=object_ref("inbound_document", row.document_id),
            detail={"idempotency_key": str(row.id), "error_class": error[:64]},
        )
