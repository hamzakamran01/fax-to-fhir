"""Missing-information outreach service (PRD F13): draft, approve, mark as sent.

* :func:`outreach_view` computes, per referral segment, what is missing from the
  reviewed values (edits included) and drafts the fax-back letter, and lists the
  requests already made.
* :func:`request_outreach` records a staff-approved request under a client-chosen
  idempotency key and queues its FHIR write (``outreach_requests`` outbox) in the
  same transaction. Replaying the key returns the same request.
* :func:`mark_sent` records that staff faxed the letter. The system never sends.

The letter and values are PHI: stored, never logged. Audit details carry rule
codes, counts and ids only.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from faxfhir_core.outreach import (
    RULE_BY_ITEM,
    RULES_VERSION,
    ClinicContact,
    MissingItem,
    detect_missing,
    draft_letter,
    parse_items,
    parse_letter,
    request_reference,
)
from faxfhir_core.review import FinalValue, final_values
from faxfhir_core.schemas import DocType, ExtractionResult
from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.models import Extraction, OutreachRequest, Page
from faxfhir_platform.review import (
    ReviewError,
    _checks,
    _document,
    _edits,
    _extractions,
    _reviewable,
)

REQUEST_FORMAT = "1"
INVALID = "invalid"


def _segment_doc_types(session: Session, document_id: uuid.UUID) -> dict[int, set[DocType]]:
    types: dict[int, set[DocType]] = {}
    for segment_no, doc_type in session.execute(
        select(Page.segment_no, Page.doc_type).where(Page.document_id == document_id)
    ):
        if segment_no is not None and doc_type:
            try:
                types.setdefault(segment_no, set()).add(DocType(doc_type))
            except ValueError:
                continue
    return types


def _invalid_paths(extraction: Extraction, edited: Mapping[str, FinalValue]) -> set[str]:
    """Fields whose model value failed validation and that no reviewer has changed."""
    invalid = set()
    for path, field in _checks(extraction).items():
        base = path.split("[", 1)[0]
        status = (field.get("check") or {}).get("status")
        if status == INVALID and base not in edited:
            invalid.add(base)
    return invalid


def request_status(row: OutreachRequest) -> dict[str, Any]:
    """One request as staff see it. Contains the letter (PHI) for printing."""
    return {
        "request_id": str(row.id),
        "reference": request_reference(row.id),
        "segment_no": row.segment_no,
        "items": list(row.items),
        "letter": row.request.get("letter"),
        "requested_by": row.requested_by,
        "requested_at": row.requested_at.isoformat(),
        "write_state": row.state,
        "attempts": row.attempts,
        "last_error": row.last_error,
        "written_at": row.written_at.isoformat() if row.written_at else None,
        "communication_request": next(
            (v for v in (row.resource_ids or {}).values() if v.startswith("CommunicationRequest/")),
            None,
        ),
        "sent_by": row.sent_by,
        "sent_at": row.sent_at.isoformat() if row.sent_at else None,
    }


def outreach_view(
    session: Session,
    document_id: uuid.UUID,
    *,
    clinic: ClinicContact,
    today: dt.date,
    request_id: uuid.UUID,
) -> dict[str, Any]:
    """Per segment: missing items and a draft letter quoting ``request_id``. Contains PHI."""
    doc = _document(session, document_id)
    edits = _edits(session, document_id)
    doc_types = _segment_doc_types(session, document_id)
    reference = request_reference(request_id)
    segments = []
    for extraction in _extractions(session, document_id):
        seg = extraction.segment_no
        result = ExtractionResult.model_validate(extraction.result)
        segment_edits = edits.get(seg, {})
        values = final_values(result, segment_edits)
        items = detect_missing(
            values,
            invalid_paths=_invalid_paths(extraction, segment_edits),
            attachments=doc_types.get(seg),
        )
        segments.append(
            {
                "segment_no": seg,
                "items": [
                    {
                        "item": i.value,
                        "request": RULE_BY_ITEM[i].request,
                        "rule": RULE_BY_ITEM[i].rule,
                    }
                    for i in items
                ],
                "letter": draft_letter(
                    values,
                    items,
                    clinic=clinic,
                    received_on=doc.received_at.date(),
                    today=today,
                    reference=reference,
                )
                if items
                else None,
            }
        )
    rows = session.execute(
        select(OutreachRequest)
        .where(OutreachRequest.document_id == document_id)
        .order_by(OutreachRequest.requested_at)
    ).scalars()
    return {
        "document_id": str(doc.id),
        "request_id": str(request_id),
        "reference": reference,
        "rules_version": RULES_VERSION,
        "all_items": [
            {"item": i.value, "request": RULE_BY_ITEM[i].request, "rule": RULE_BY_ITEM[i].rule}
            for i in MissingItem
        ],
        "segments": segments,
        "requests": [request_status(r) for r in rows],
    }


def letter_for(
    session: Session,
    document_id: uuid.UUID,
    *,
    segment_no: int,
    items: object,
    clinic: ClinicContact,
    today: dt.date,
    request_id: uuid.UUID,
) -> str:
    """The draft letter for staff's chosen items (they may add or drop detected ones)."""
    doc = _document(session, document_id)
    extraction = next(
        (e for e in _extractions(session, document_id) if e.segment_no == segment_no), None
    )
    if extraction is None:
        raise ReviewError("segment_not_found")
    try:
        chosen = parse_items(items)
    except ValueError as exc:
        raise ReviewError("invalid_request", [str(exc)]) from None
    values = final_values(
        ExtractionResult.model_validate(extraction.result),
        _edits(session, document_id).get(segment_no, {}),
    )
    return draft_letter(
        values,
        chosen,
        clinic=clinic,
        received_on=doc.received_at.date(),
        today=today,
        reference=request_reference(request_id),
    )


@dataclass(frozen=True, slots=True)
class OutreachResult:
    request_id: uuid.UUID
    replayed: bool


def request_outreach(
    session: Session,
    document_id: uuid.UUID,
    *,
    request_id: uuid.UUID,
    segment_no: int,
    items: object,
    letter: object,
    actor_id: str,
    now: dt.datetime,
) -> OutreachResult:
    """Record a staff-approved request and queue its FHIR write, atomically."""
    existing = session.get(OutreachRequest, request_id)
    if existing is not None:
        if existing.document_id == document_id and existing.segment_no == segment_no:
            return OutreachResult(request_id, replayed=True)
        raise ReviewError("idempotency_key_reused")
    doc = _document(session, document_id, lock=True)
    _reviewable(doc, actor_id)
    extraction = next(
        (e for e in _extractions(session, document_id) if e.segment_no == segment_no), None
    )
    if extraction is None:
        raise ReviewError("segment_not_found")
    try:
        chosen = parse_items(items)
        text = parse_letter(letter)
    except ValueError as exc:
        raise ReviewError("invalid_request", [str(exc)]) from None
    values = final_values(
        ExtractionResult.model_validate(extraction.result),
        _edits(session, document_id).get(segment_no, {}),
    )
    codes = [i.value for i in chosen]
    session.add(
        OutreachRequest(
            id=request_id,
            document_id=document_id,
            segment_no=segment_no,
            items=codes,
            rules_version=RULES_VERSION,
            request={"format": REQUEST_FORMAT, "values": values, "letter": text},
            requested_by=actor_id,
            requested_at=now,
            state="pending",
            next_attempt_at=func.now(),
        )
    )
    record_event(
        session,
        actor=f"Practitioner/{actor_id}",
        action="outreach.requested",
        object_ref=object_ref("inbound_document", document_id),
        payload={"segment_no": segment_no, "items": codes, "letter": text, "values": values},
        detail={
            "idempotency_key": str(request_id),
            "segment_no": segment_no,
            "items": ",".join(codes),
            "count": len(codes),
        },
    )
    return OutreachResult(request_id, replayed=False)


def mark_sent(session: Session, request_id: uuid.UUID, *, actor_id: str, now: dt.datetime) -> bool:
    """Record that staff faxed the letter. Returns False when it was already recorded."""
    row = session.execute(
        select(OutreachRequest).where(OutreachRequest.id == request_id).with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise ReviewError("not_found")
    if row.sent_at is not None:
        return False
    row.sent_by, row.sent_at, row.updated_at = actor_id, now, now
    record_event(
        session,
        actor=f"Practitioner/{actor_id}",
        action="outreach.sent",
        object_ref=object_ref("inbound_document", row.document_id),
        detail={"idempotency_key": str(row.id), "segment_no": row.segment_no},
    )
    return True
