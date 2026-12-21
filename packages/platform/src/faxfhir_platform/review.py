"""Document review service (PRD F8, F9 hand-off): detail, edits, approve, reject, retry.

The only path to a FHIR write starts here: :func:`approve` moves a document to
APPROVED and inserts its outbox row (``fhir_writes``) in the same transaction,
under an idempotency key chosen by the client. Replaying the same key returns
the same approval; a second, different approval of one document is refused.

Every decision is an audit event. Values shown and edited here are PHI and are
never logged; audit details carry field paths, codes and counts only.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from faxfhir_core.review import (
    EDITABLE_FIELDS,
    FinalValue,
    PatientChoice,
    RejectReason,
    approval_problems,
    extracted_values,
    final_values,
    parse_edit,
)
from faxfhir_core.schemas import ExtractionResult
from faxfhir_core.second_read import from_json as second_reads
from faxfhir_core.state import DocumentState
from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.models import (
    Extraction,
    FhirWrite,
    InboundDocument,
    Page,
    PatientMatch,
    ReviewerEdit,
)
from faxfhir_platform.documents import StaleStateError, transition
from faxfhir_platform.review_queue import QUEUE_STATES

APPROVAL_FORMAT = "1"


class ReviewError(Exception):
    """A review action that cannot be honored. ``reason`` is a stable code, safe to log."""

    def __init__(self, reason: str, problems: list[str] | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.problems = problems or []


# --------------------------------------------------------------------------- loading


def _document(session: Session, document_id: uuid.UUID, *, lock: bool = False) -> InboundDocument:
    stmt = select(InboundDocument).where(InboundDocument.id == document_id)
    doc = session.execute(stmt.with_for_update() if lock else stmt).scalar_one_or_none()
    if doc is None:
        raise ReviewError("not_found")
    return doc


def _reviewable(doc: InboundDocument, actor_id: str) -> None:
    if doc.state not in {s.value for s in QUEUE_STATES}:
        raise ReviewError("not_in_queue")
    if doc.assigned_to is not None and doc.assigned_to != actor_id:
        raise ReviewError("assigned_to_other")


def _extractions(session: Session, document_id: uuid.UUID) -> list[Extraction]:
    return list(
        session.execute(
            select(Extraction)
            .where(Extraction.document_id == document_id)
            .order_by(Extraction.segment_no)
        ).scalars()
    )


def _edits(session: Session, document_id: uuid.UUID) -> dict[int, dict[str, FinalValue]]:
    """Latest edit per (segment, field)."""
    latest: dict[int, dict[str, FinalValue]] = {}
    for edit in session.execute(
        select(ReviewerEdit)
        .where(ReviewerEdit.document_id == document_id)
        .order_by(ReviewerEdit.edited_at, ReviewerEdit.id)
    ).scalars():
        latest.setdefault(edit.segment_no, {})[edit.field_path] = edit.after
    return latest


def _matches(session: Session, document_id: uuid.UUID) -> dict[int, PatientMatch]:
    return {
        m.segment_no: m
        for m in session.execute(
            select(PatientMatch).where(PatientMatch.document_id == document_id)
        ).scalars()
    }


def _evidence(result: ExtractionResult, path: str) -> list[dict[str, Any]]:
    if path == "referral.reason_icd10":
        items = list(result.referral.reason_icd10)
    else:
        node: Any = result
        for part in path.split("."):
            node = getattr(node, part)
        items = [node]
    out = []
    for item in items:
        if item.evidence is not None:
            box = item.evidence.bbox
            out.append(
                {
                    "page": item.evidence.page,
                    "bbox": [box.x0, box.y0, box.x1, box.y1],
                    "raw_text": item.evidence.raw_text,
                    "confidence": item.confidence,
                }
            )
    return out


def _field_flags(doc: InboundDocument, segment_no: int) -> dict[str, dict[str, Any]]:
    for segment in (doc.routing or {}).get("segments") or ():
        if segment.get("segment_no") == segment_no:
            return {f["path"]: f for f in segment.get("fields") or ()}
    return {}


def _checks(extraction: Extraction) -> dict[str, dict[str, Any]]:
    fields = (extraction.validation or {}).get("fields") or ()
    return {f["path"]: f for f in fields}


def review_detail(session: Session, document_id: uuid.UUID) -> dict[str, Any]:
    """Everything the evidence viewer needs for one document. Contains PHI."""
    doc = _document(session, document_id)
    pages = session.execute(
        select(Page).where(Page.document_id == document_id).order_by(Page.page_no)
    ).scalars()
    edits = _edits(session, document_id)
    matches = _matches(session, document_id)
    segments = []
    for extraction in _extractions(session, document_id):
        result = ExtractionResult.model_validate(extraction.result)
        model = extracted_values(result)
        segment_edits = edits.get(extraction.segment_no, {})
        current = final_values(result, segment_edits)
        flags = _field_flags(doc, extraction.segment_no)
        checks = _checks(extraction)
        readings = second_reads(extraction.second_read)
        fields = []
        for path, kind in EDITABLE_FIELDS.items():
            flag = flags.get(path) or flags.get(f"{path}[0]") or {}
            check = (checks.get(path) or checks.get(f"{path}[0]") or {}).get("check")
            fields.append(
                {
                    "path": path,
                    "kind": kind.value,
                    "model_value": model[path],
                    "value": current[path],
                    "edited": path in segment_edits,
                    "evidence": _evidence(result, path),
                    "confidence": flag.get("confidence"),
                    "critical": bool(flag.get("critical")),
                    "highlight": bool(flag.get("highlight")),
                    "reason": flag.get("reason"),
                    # Set only when the two readers differ. A hint: it never replaces the value.
                    "second_reading": readings[path].value if path in readings else None,
                    "check": None
                    if check is None
                    else {"status": check.get("status"), "code": check.get("code")},
                }
            )
        match = matches.get(extraction.segment_no)
        segments.append(
            {
                "segment_no": extraction.segment_no,
                "fields": fields,
                "missing": [m.model_dump() for m in result.missing],
                "match": None
                if match is None
                else {
                    "decision": match.decision,
                    "best_fhir_id": match.best_fhir_id,
                    "best_score": match.best_score,
                    "candidates": [
                        {"fhir_id": c["fhir_id"], "score": c["score"]} for c in match.candidates
                    ],
                },
            }
        )
    write = session.execute(
        select(FhirWrite).where(FhirWrite.document_id == document_id)
    ).scalar_one_or_none()
    return {
        "document_id": str(doc.id),
        "state": doc.state,
        "state_version": doc.state_version,
        "priority": doc.priority,
        "received_at": doc.received_at.isoformat(),
        "sla_due_at": doc.sla_due_at.isoformat() if doc.sla_due_at else None,
        "source": doc.source,
        "page_count": doc.page_count,
        "attention_reason": doc.attention_reason,
        "reasons": list((doc.routing or {}).get("reasons") or ()),
        "assigned_to": doc.assigned_to,
        "reviewed_by": doc.reviewed_by,
        "reject_reason": doc.reject_reason,
        "purged_at": doc.purged_at.isoformat() if doc.purged_at else None,
        "pages": [
            {
                "page_no": p.page_no,
                "doc_type": p.doc_type,
                "segment_no": p.segment_no,
                "quality_score": p.quality_score,
                "needs_refax": p.needs_refax,
            }
            for p in pages
        ],
        "segments": segments,
        "write": None if write is None else write_status(write),
    }


def write_status(write: FhirWrite) -> dict[str, Any]:
    return {
        "idempotency_key": str(write.idempotency_key),
        "state": write.state,
        "attempts": write.attempts,
        "last_error": write.last_error,
        "written_at": write.written_at.isoformat() if write.written_at else None,
        "created_count": write.created_count,
        "existing_count": write.existing_count,
        "resource_ids": write.resource_ids,
    }


def page_image_key(session: Session, document_id: uuid.UUID, page_no: int) -> str:
    key = session.execute(
        select(Page.image_key).where(Page.document_id == document_id, Page.page_no == page_no)
    ).scalar_one_or_none()
    if key is None:
        raise ReviewError("not_found")
    return key


def original_object(session: Session, document_id: uuid.UUID) -> tuple[str, str]:
    """Storage key and content type of the original fax (linked from DocumentReference)."""
    row = session.execute(
        select(InboundDocument.storage_key, InboundDocument.content_type).where(
            InboundDocument.id == document_id, InboundDocument.original_purged_at.is_(None)
        )
    ).one_or_none()
    if row is None:
        raise ReviewError("not_found")
    return row.storage_key, row.content_type


# --------------------------------------------------------------------------- edits


def edit_field(
    session: Session,
    document_id: uuid.UUID,
    *,
    segment_no: int,
    field_path: str,
    raw: object,
    editor_id: str,
    now: dt.datetime,
) -> tuple[FinalValue, bool]:
    """Record one reviewer edit. Returns the stored value and whether anything changed."""
    doc = _document(session, document_id, lock=True)
    _reviewable(doc, editor_id)
    extraction = session.get(Extraction, (document_id, segment_no))
    if extraction is None:
        raise ReviewError("segment_not_found")
    value = parse_edit(field_path, raw)
    result = ExtractionResult.model_validate(extraction.result)
    before = final_values(result, _edits(session, document_id).get(segment_no, {}))[field_path]
    if before == value:
        return value, False
    if doc.assigned_to is None:
        doc.assigned_to, doc.assigned_at = editor_id, now
    session.add(
        ReviewerEdit(
            document_id=document_id,
            segment_no=segment_no,
            field_path=field_path,
            before=before,
            after=value,
            editor=editor_id,
            edited_at=now,
        )
    )
    doc.updated_at = now
    record_event(
        session,
        actor=f"Practitioner/{editor_id}",
        action="review.field_edited",
        object_ref=object_ref("inbound_document", document_id),
        payload={"segment_no": segment_no, "field": field_path, "before": before, "after": value},
        detail={"field": field_path, "segment_no": segment_no},
    )
    return value, True


# --------------------------------------------------------------------------- decisions


@dataclass(frozen=True, slots=True)
class ApprovalResult:
    idempotency_key: uuid.UUID
    replayed: bool


def _choice(
    match: PatientMatch | None, requested: PatientChoice | None, problems: list[str], seg: int
) -> PatientChoice:
    allowed = set()
    if match is not None:
        allowed = {c["fhir_id"] for c in match.candidates}
        if match.best_fhir_id:
            allowed.add(match.best_fhir_id)
    if requested is not None:
        if requested.existing_id is not None and requested.existing_id not in allowed:
            problems.append(f"segment:{seg}:patient_not_a_candidate")
        return requested
    if match is not None and match.decision == "existing" and match.best_fhir_id:
        return PatientChoice(existing_id=match.best_fhir_id)
    if match is not None and match.decision == "possible_duplicate":
        problems.append(f"segment:{seg}:patient_choice_required")
    return PatientChoice()


def approve(
    session: Session,
    document_id: uuid.UUID,
    *,
    idempotency_key: uuid.UUID,
    approver_id: str,
    expected_version: int,
    patient_choices: Mapping[int, PatientChoice],
    now: dt.datetime,
) -> ApprovalResult:
    """Approve a reviewed document and queue its FHIR write (outbox), atomically."""
    existing = session.execute(
        select(FhirWrite).where(FhirWrite.document_id == document_id)
    ).scalar_one_or_none()
    if existing is not None:
        if existing.idempotency_key == idempotency_key:
            return ApprovalResult(idempotency_key, replayed=True)
        raise ReviewError("already_approved")
    if session.get(FhirWrite, idempotency_key) is not None:
        raise ReviewError("idempotency_key_reused")

    doc = _document(session, document_id, lock=True)
    _reviewable(doc, approver_id)
    if doc.state_version != expected_version:
        raise ReviewError("stale")
    extractions = _extractions(session, document_id)
    if not extractions:
        raise ReviewError("nothing_to_approve")
    edits = _edits(session, document_id)
    matches = _matches(session, document_id)
    problems: list[str] = []
    segments = []
    for extraction in extractions:
        seg = extraction.segment_no
        values = final_values(
            ExtractionResult.model_validate(extraction.result), edits.get(seg, {})
        )
        choice = _choice(matches.get(seg), patient_choices.get(seg), problems, seg)
        problems += [f"segment:{seg}:{p}" for p in approval_problems(values, choice)]
        segments.append(
            {
                "segment_no": seg,
                "values": values,
                "existing_patient_id": choice.existing_id,
                "new_patient_uuid": str(uuid.uuid4()),
            }
        )
    unknown = set(patient_choices) - {e.segment_no for e in extractions}
    problems += [f"segment:{s}:not_found" for s in sorted(unknown)]
    if problems:
        raise ReviewError("approval_blocked", problems)

    try:
        transition(
            session,
            document_id=document_id,
            current=DocumentState(doc.state),
            target=DocumentState.APPROVED,
            expected_version=expected_version,
            actor=f"Practitioner/{approver_id}",
        )
    except StaleStateError:
        raise ReviewError("stale") from None
    session.execute(
        update(InboundDocument)
        .where(InboundDocument.id == document_id)
        .values(reviewed_by=approver_id, reviewed_at=now)
    )
    session.add(
        FhirWrite(
            idempotency_key=idempotency_key,
            document_id=document_id,
            approved_by=approver_id,
            approved_at=now,
            request={"format": APPROVAL_FORMAT, "segments": segments},
            state="pending",
            # Due "now" by the database clock, the clock the relay compares with.
            next_attempt_at=func.now(),
        )
    )
    record_event(
        session,
        actor=f"Practitioner/{approver_id}",
        action="review.approved",
        object_ref=object_ref("inbound_document", document_id),
        payload={"segments": segments},
        detail={"idempotency_key": str(idempotency_key), "count": len(segments)},
    )
    return ApprovalResult(idempotency_key, replayed=False)


def reject(
    session: Session,
    document_id: uuid.UUID,
    *,
    reason: RejectReason,
    reviewer_id: str,
    expected_version: int,
    now: dt.datetime,
) -> None:
    doc = _document(session, document_id, lock=True)
    _reviewable(doc, reviewer_id)
    if doc.state_version != expected_version:
        raise ReviewError("stale")
    try:
        transition(
            session,
            document_id=document_id,
            current=DocumentState(doc.state),
            target=DocumentState.REJECTED,
            expected_version=expected_version,
            actor=f"Practitioner/{reviewer_id}",
            reason_code=reason.value,
        )
    except StaleStateError:
        raise ReviewError("stale") from None
    session.execute(
        update(InboundDocument)
        .where(InboundDocument.id == document_id)
        .values(reviewed_by=reviewer_id, reviewed_at=now, reject_reason=reason.value)
    )


def retry_write(session: Session, document_id: uuid.UUID, *, actor: str, now: dt.datetime) -> None:
    """Send a failed write again (supervisor). The relay picks it up at once."""
    doc = _document(session, document_id, lock=True)
    write = session.execute(
        select(FhirWrite).where(FhirWrite.document_id == document_id).with_for_update()
    ).scalar_one_or_none()
    if write is None or doc.state != DocumentState.WRITE_FAILED.value or write.state != "failed":
        raise ReviewError("not_failed")
    write.state = "pending"
    write.attempts = 0
    write.next_attempt_at = func.now()
    write.updated_at = now
    record_event(
        session,
        actor=actor,
        action="fhir.write_retry_requested",
        object_ref=object_ref("inbound_document", document_id),
        detail={"idempotency_key": str(write.idempotency_key)},
    )
