"""Patient confirmation relay (PRD F19, ADR 0022): send approved SMS at most once.

The FHIR relays can resend because every entry is a conditional create. An SMS
cannot be recalled and providers take no idempotency key, so this relay never
sends twice:

1. **Claim** a due ``pending`` row with ``FOR UPDATE SKIP LOCKED``, mark it
   ``sending`` and **commit** before calling the provider.
2. **Kill switch**: ``writes_paused`` stops SMS too; it is checked before the
   claim and the claim is given back if it flips before the send.
3. **Send**, then record ``sent`` with the provider's message id.
4. On failure, only a :data:`~faxfhir_core.confirmation.SendOutcome.NOT_SENT`
   error (the request never reached the provider) is retried with backoff.
   A rejection is ``failed``. Anything else, and a ``sending`` row whose lease
   expired (the worker died mid-send), is ``unknown``: a person checks the
   provider console and resolves it.

Logs carry ids, states and error classes; never the number or the message.
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from dataclasses import dataclass

from opentelemetry.trace import StatusCode
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_core.confirmation import SendOutcome
from faxfhir_core.providers import SMSError, SMSProvider
from faxfhir_core.retry import RetryPolicy
from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import PatientConfirmation
from faxfhir_platform.flags import writes_paused
from faxfhir_platform.telemetry import tracer
from faxfhir_worker.relay import LEASE, RelayResult

log = logging.getLogger("faxfhir.worker.confirmation")

ACTOR = "system:worker:patient_confirmation"
DEFAULT_POLICY = RetryPolicy(max_attempts=5, base_seconds=5.0, cap_seconds=300.0)


@dataclass(frozen=True, slots=True)
class _Claim:
    confirmation_id: uuid.UUID
    document_id: uuid.UUID
    attempt: int
    phone: str
    message: str


def _now(session: Session) -> dt.datetime:
    value: dt.datetime = session.execute(select(func.now())).scalar_one()
    return value


@dataclass
class ConfirmationRelay:
    session_factory: sessionmaker[Session]
    sms: SMSProvider
    worker_id: str
    lease: dt.timedelta = LEASE
    policy: RetryPolicy = DEFAULT_POLICY

    def run_once(self) -> RelayResult:
        with session_scope(self.session_factory) as session:
            if writes_paused(session):
                return RelayResult.PAUSED
            if self._park_expired(session):
                return RelayResult.UNKNOWN
            claimed = self._claim(session)
        if claimed is None:
            return RelayResult.IDLE
        attributes: dict[str, str | int] = {
            "faxfhir.idempotency_key": str(claimed.confirmation_id),
            "faxfhir.document_id": str(claimed.document_id),
            "faxfhir.attempt": claimed.attempt,
            "faxfhir.sms_provider": self.sms.name,
        }
        with tracer().start_as_current_span("sms.confirmation_send", attributes=attributes) as span:
            outcome = self._send(claimed)
            span.set_attribute("faxfhir.outcome", outcome.value)
            if outcome not in (RelayResult.WRITTEN, RelayResult.PAUSED):
                span.set_status(StatusCode.ERROR)
        return outcome

    def _park_expired(self, session: Session) -> bool:
        """A ``sending`` row past its lease may have been sent: park it as unknown."""
        now = _now(session)
        row = session.execute(
            select(PatientConfirmation)
            .where(
                PatientConfirmation.state == "sending",
                PatientConfirmation.locked_at < now - self.lease,
            )
            .limit(1)
            .with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if row is None:
            return False
        self._finish(session, row, "unknown", "LeaseExpired", now)
        return True

    def _claim(self, session: Session) -> _Claim | None:
        now = _now(session)
        row = session.execute(
            select(PatientConfirmation)
            .where(
                PatientConfirmation.state == "pending", PatientConfirmation.next_attempt_at <= now
            )
            .order_by(PatientConfirmation.next_attempt_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if row is None:
            return None
        row.state, row.locked_by, row.locked_at = "sending", self.worker_id, now
        row.attempts += 1
        row.provider = self.sms.name
        row.updated_at = now
        return _Claim(row.id, row.document_id, row.attempts, row.phone_e164, row.message)

    def _held(self, session: Session, claimed: _Claim) -> PatientConfirmation | None:
        row = session.execute(
            select(PatientConfirmation)
            .where(PatientConfirmation.id == claimed.confirmation_id)
            .with_for_update()
        ).scalar_one()
        if row.state != "sending" or row.locked_by != self.worker_id:
            return None
        return row

    def _send(self, claimed: _Claim) -> RelayResult:
        with session_scope(self.session_factory) as session:
            if writes_paused(session):
                row = self._held(session, claimed)
                if row is not None:
                    row.state, row.locked_by, row.locked_at = "pending", None, None
                    row.attempts = max(0, row.attempts - 1)
                return RelayResult.PAUSED
        try:
            message_id = self.sms.send(
                to_e164=claimed.phone,
                body=claimed.message,
                client_reference=str(claimed.confirmation_id),
            )
        except SMSError as exc:
            return self._failed(claimed, exc.outcome, exc.error_class)
        except Exception as exc:
            return self._failed(claimed, SendOutcome.UNKNOWN.value, type(exc).__name__)
        with session_scope(self.session_factory) as session:
            row = self._held(session, claimed)
            if row is None:
                log.warning(
                    "confirmation lease lost after send",
                    extra={"idempotency_key": str(claimed.confirmation_id)},
                )
                return RelayResult.LEASE_LOST
            now = _now(session)
            row.provider_message_id = message_id[:64]
            row.sent_at = now
            self._finish(session, row, "sent", None, now)
        log.info(
            "confirmation sent",
            extra={"idempotency_key": str(claimed.confirmation_id), "attempt": claimed.attempt},
        )
        return RelayResult.WRITTEN

    def _failed(self, claimed: _Claim, outcome: str, error: str) -> RelayResult:
        with session_scope(self.session_factory) as session:
            row = self._held(session, claimed)
            if row is None:
                return RelayResult.LEASE_LOST
            now = _now(session)
            if outcome == SendOutcome.NOT_SENT.value and not (
                self.policy.exhausted(claimed.attempt) or claimed.attempt >= row.max_attempts
            ):
                delay = dt.timedelta(seconds=self.policy.delay(claimed.attempt))
                row.state, row.locked_by, row.locked_at = "pending", None, None
                row.next_attempt_at = now + delay
                row.last_error, row.updated_at = error[:128], now
                result = RelayResult.RETRY_SCHEDULED
            elif outcome == SendOutcome.UNKNOWN.value:
                self._finish(session, row, "unknown", error, now)
                result = RelayResult.UNKNOWN
            else:
                self._finish(session, row, "failed", error, now)
                result = RelayResult.FAILED
        log.warning(
            "confirmation send failed",
            extra={
                "idempotency_key": str(claimed.confirmation_id),
                "attempt": claimed.attempt,
                "error_class": error,
                "outcome": result.value,
            },
        )
        return result

    @staticmethod
    def _finish(
        session: Session,
        row: PatientConfirmation,
        state: str,
        error: str | None,
        now: dt.datetime,
    ) -> None:
        row.state, row.locked_by, row.locked_at = state, None, None
        row.last_error = error[:128] if error else None
        row.updated_at = now
        detail: dict[str, str | int] = {"idempotency_key": str(row.id), "outcome": state}
        if error:
            detail["error_class"] = error[:64]
        record_event(
            session,
            actor=ACTOR,
            action=f"confirmation.{state}",
            object_ref=object_ref("inbound_document", row.document_id),
            detail=detail,
        )
