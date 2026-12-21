"""Patient confirmation service (PRD F19, ADR 0022): approve, resolve, record replies.

* :func:`confirmation_view` lists, per approved referral segment, whether the
  patient can be texted (a valid US number, no opt-out, none already queued) and
  the exact message, plus the confirmations made so far. Numbers are masked.
* :func:`request_confirmation` records a staff-approved SMS under a client-chosen
  idempotency key in the ``patient_confirmations`` outbox; the worker sends it
  at most once.
* :func:`resolve_unknown` lets staff record what the provider console shows for
  a send whose outcome was unknown.
* :func:`record_reply` classifies an inbound reply. The reply text is never
  stored or logged; only its class (confirmed, wrong number, opted out, other).

Only approved referrals qualify: the number comes from the approval snapshot,
the values a person signed off on. Audit details carry ids, segment numbers
and outcome codes.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from faxfhir_core.confirmation import (
    TEMPLATE_VERSION,
    ClinicIdentity,
    Reply,
    confirmation_message,
    parse_reply,
    sms_number,
)
from faxfhir_core.state import DocumentState
from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.models import FhirWrite, InboundDocument, PatientConfirmation
from faxfhir_platform.review import ReviewError

ELIGIBLE_STATES = frozenset(
    {DocumentState.APPROVED.value, DocumentState.WRITING.value, DocumentState.WRITTEN.value}
)
ACTIVE_STATES = ("pending", "sending", "sent", "unknown")
"""A confirmation in one of these states blocks another one for the same referral."""


@dataclass(frozen=True, slots=True)
class ConfirmationResult:
    confirmation_id: uuid.UUID
    replayed: bool


def mask_phone(e164: str) -> str:
    """``+14135550142`` to ``(***) ***-0142``: enough for staff to recognize it."""
    if not e164:
        return "deleted"  # by retention, ADR 0031
    return f"(***) ***-{e164[-4:]}"


def _approved_segments(session: Session, document_id: uuid.UUID) -> list[dict[str, Any]]:
    doc = session.get(InboundDocument, document_id)
    if doc is None:
        raise ReviewError("not_found")
    if doc.state not in ELIGIBLE_STATES:
        return []
    write = session.execute(
        select(FhirWrite).where(FhirWrite.document_id == document_id)
    ).scalar_one_or_none()
    if write is None:
        return []
    segments: list[dict[str, Any]] = write.request.get("segments", [])
    return segments


def _phone_of(segment: dict[str, Any]) -> str | None:
    raw = segment.get("values", {}).get("patient.phone")
    return sms_number(raw) if isinstance(raw, str) else None


def _opted_out(session: Session, phone: str) -> bool:
    found = session.execute(
        select(func.count())
        .select_from(PatientConfirmation)
        .where(PatientConfirmation.phone_e164 == phone, PatientConfirmation.reply == "opted_out")
    ).scalar_one()
    return bool(found)


def _rows(session: Session, document_id: uuid.UUID) -> list[PatientConfirmation]:
    return list(
        session.execute(
            select(PatientConfirmation)
            .where(PatientConfirmation.document_id == document_id)
            .order_by(PatientConfirmation.requested_at)
        ).scalars()
    )


def confirmation_status(row: PatientConfirmation) -> dict[str, Any]:
    return {
        "confirmation_id": str(row.id),
        "segment_no": row.segment_no,
        "phone": mask_phone(row.phone_e164),
        "state": row.state,
        "attempts": row.attempts,
        "provider": row.provider,
        "simulated": bool(row.provider_message_id and row.provider_message_id.startswith("SIM")),
        "last_error": row.last_error,
        "requested_by": row.requested_by,
        "requested_at": row.requested_at.isoformat(),
        "sent_at": row.sent_at.isoformat() if row.sent_at else None,
        "resolved_by": row.resolved_by,
        "reply": row.reply,
        "replied_at": row.replied_at.isoformat() if row.replied_at else None,
    }


def _blocker(
    session: Session, segment: dict[str, Any], rows: list[PatientConfirmation]
) -> tuple[str | None, str | None]:
    """(phone, reason it cannot be texted or None)."""
    raw = segment.get("values", {}).get("patient.phone")
    if not raw:
        return None, "no_phone"
    phone = _phone_of(segment)
    if phone is None:
        return None, "invalid_phone"
    if _opted_out(session, phone):
        return phone, "opted_out"
    seg = segment["segment_no"]
    if any(r.segment_no == seg and r.state in ACTIVE_STATES for r in rows):
        return phone, "already_requested"
    return phone, None


def confirmation_view(
    session: Session,
    document_id: uuid.UUID,
    *,
    clinic: ClinicIdentity,
    provider: str | None,
    confirmation_id: uuid.UUID,
) -> dict[str, Any]:
    """Eligibility per approved segment, the message, and confirmations so far."""
    segments = _approved_segments(session, document_id)
    rows = _rows(session, document_id)
    view_segments = []
    for segment in segments:
        phone, blocked = _blocker(session, segment, rows)
        view_segments.append(
            {
                "segment_no": segment["segment_no"],
                "phone": mask_phone(phone) if phone else None,
                "can_send": blocked is None,
                "blocked_reason": blocked,
            }
        )
    return {
        "document_id": str(document_id),
        "eligible": bool(segments),
        "provider": provider,
        "message": confirmation_message(clinic),
        "template_version": TEMPLATE_VERSION,
        "confirmation_id": str(confirmation_id),
        "segments": view_segments,
        "confirmations": [confirmation_status(r) for r in rows],
    }


def request_confirmation(
    session: Session,
    document_id: uuid.UUID,
    *,
    confirmation_id: uuid.UUID,
    segment_no: int,
    clinic: ClinicIdentity,
    actor_id: str,
    now: dt.datetime,
) -> ConfirmationResult:
    """Record a staff-approved SMS for the worker to send. Replays return the same row."""
    existing = session.get(PatientConfirmation, confirmation_id)
    if existing is not None:
        if existing.document_id == document_id and existing.segment_no == segment_no:
            return ConfirmationResult(confirmation_id, replayed=True)
        raise ReviewError("idempotency_key_reused")
    doc = session.execute(
        select(InboundDocument).where(InboundDocument.id == document_id).with_for_update()
    ).scalar_one_or_none()
    if doc is None:
        raise ReviewError("not_found")
    segment = next(
        (s for s in _approved_segments(session, document_id) if s["segment_no"] == segment_no),
        None,
    )
    if segment is None:
        raise ReviewError("not_approved")
    phone, blocked = _blocker(session, segment, _rows(session, document_id))
    if blocked is not None or phone is None:
        raise ReviewError(blocked or "invalid_phone")
    session.add(
        PatientConfirmation(
            id=confirmation_id,
            document_id=document_id,
            segment_no=segment_no,
            phone_e164=phone,
            message=confirmation_message(clinic),
            template_version=TEMPLATE_VERSION,
            state="pending",
            requested_by=actor_id,
            requested_at=now,
            next_attempt_at=func.now(),
        )
    )
    record_event(
        session,
        actor=f"Practitioner/{actor_id}",
        action="confirmation.requested",
        object_ref=object_ref("inbound_document", document_id),
        payload={"segment_no": segment_no, "phone": phone},
        detail={"idempotency_key": str(confirmation_id), "segment_no": segment_no},
    )
    return ConfirmationResult(confirmation_id, replayed=False)


def resolve_unknown(
    session: Session,
    confirmation_id: uuid.UUID,
    *,
    delivered: bool,
    actor_id: str,
    now: dt.datetime,
) -> bool:
    """Record what the provider console shows for an ``unknown`` send. False if not unknown."""
    row = session.execute(
        select(PatientConfirmation)
        .where(PatientConfirmation.id == confirmation_id)
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise ReviewError("not_found")
    if row.state != "unknown":
        return False
    row.state = "sent" if delivered else "failed"
    if delivered:
        row.sent_at = now
    row.resolved_by, row.updated_at = actor_id, now
    record_event(
        session,
        actor=f"Practitioner/{actor_id}",
        action="confirmation.resolved",
        object_ref=object_ref("inbound_document", row.document_id),
        detail={"idempotency_key": str(row.id), "outcome": row.state},
    )
    return True


def record_reply(session: Session, *, from_e164: str, body: str, now: dt.datetime) -> Reply | None:
    """Attach a reply to the latest sent confirmation to that number.

    Returns its class, or None when no sent confirmation matches (the reply is
    then dropped). An opt-out applies to the number even when the latest
    confirmation already has a reply.
    """
    reply = parse_reply(body)
    phone = sms_number(from_e164)
    if phone is None:
        return None
    rows = list(
        session.execute(
            select(PatientConfirmation)
            .where(PatientConfirmation.phone_e164 == phone, PatientConfirmation.state == "sent")
            .order_by(PatientConfirmation.sent_at.desc())
            .limit(1)
            .with_for_update()
        ).scalars()
    )
    if not rows:
        return None
    row = rows[0]
    if row.reply is not None and reply is not Reply.OPTED_OUT:
        return reply
    if row.reply == Reply.OPTED_OUT.value:
        return reply
    row.reply, row.replied_at, row.updated_at = reply.value, now, now
    record_event(
        session,
        actor="system:sms:inbound",
        action="confirmation.replied",
        object_ref=object_ref("inbound_document", row.document_id),
        detail={"idempotency_key": str(row.id), "outcome": reply.value},
    )
    return reply
