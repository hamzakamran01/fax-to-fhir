"""Prior auth packet service (PRD F18): store determinations, suggest links, checklists.

* :func:`save_determination` stores what the classify stage parsed from a
  ``prior_auth_decision`` segment. A rerun replaces the parse, never a link.
* :func:`prior_auth_view` is one document's prior auth picture: for referral
  segments, the checklist (with the linked determination, if any); for
  determination segments, the parsed fields with evidence, the current link and
  referrals to link to (suggestions first, then recent referrals to pick from,
  since a degraded fax may leave the member id unread).
* :func:`link_determination` and :func:`unlink_determination` record a staff
  decision with an audit event. Links are app-side notes; nothing is written
  to the FHIR server.

Determinations and candidates hold PHI (names, member ids): returned to staff,
never logged. Audit details carry ids, segment numbers and outcome codes only.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from faxfhir_core import prior_auth as pa
from faxfhir_core.review import FinalValue, final_values
from faxfhir_core.schemas import ExtractionResult
from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.models import (
    Extraction,
    InboundDocument,
    PriorAuthDetermination,
    ReviewerEdit,
)
from faxfhir_platform.outreach import _invalid_paths, _segment_doc_types
from faxfhir_platform.review import ReviewError, _document, _edits, _extractions

CANDIDATE_WINDOW = dt.timedelta(days=90)
CANDIDATE_SCAN_LIMIT = 200
"""Most recent referral segments considered for links."""
CANDIDATES_SHOWN = 15


def save_determination(
    session: Session,
    *,
    document_id: uuid.UUID,
    segment_no: int,
    determination: pa.Determination,
) -> None:
    """Upsert the parse of one determination segment; an existing staff link is kept."""
    values = {
        "parser_version": determination.parser_version,
        "result": determination.model_dump(mode="json"),
        "outcome": determination.outcome.value.value if determination.outcome.value else None,
    }
    stmt = insert(PriorAuthDetermination).values(
        document_id=document_id, segment_no=segment_no, **values
    )
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=["document_id", "segment_no"],
            set_={**values, "updated_at": stmt.excluded.updated_at},
        )
    )


# --------------------------------------------------------------------------- view


def _extracted(field: Any) -> dict[str, Any]:
    evidence = field.evidence
    return {
        "value": field.value.isoformat() if isinstance(field.value, dt.date) else field.value,
        "confidence": field.confidence,
        "evidence": None
        if evidence is None
        else {
            "page": evidence.page,
            "bbox": [evidence.bbox.x0, evidence.bbox.y0, evidence.bbox.x1, evidence.bbox.y1],
            "raw_text": evidence.raw_text,
        },
    }


def _determination_fields(det: pa.Determination) -> dict[str, Any]:
    return {
        name: _extracted(getattr(det, name))
        for name in pa.Determination.model_fields
        if name != "parser_version"
    }


def _link(row: PriorAuthDetermination) -> dict[str, Any] | None:
    if row.linked_document_id is None:
        return None
    assert row.linked_at is not None  # noqa: S101  (the link_complete constraint)
    return {
        "document_id": str(row.linked_document_id),
        "segment_no": row.linked_segment_no,
        "linked_by": row.linked_by,
        "linked_at": row.linked_at.isoformat(),
    }


def _latest_edits(
    session: Session, document_ids: Sequence[uuid.UUID]
) -> dict[tuple[uuid.UUID, int], dict[str, FinalValue]]:
    latest: dict[tuple[uuid.UUID, int], dict[str, FinalValue]] = {}
    if not document_ids:
        return latest
    for edit in session.execute(
        select(ReviewerEdit)
        .where(ReviewerEdit.document_id.in_(document_ids))
        .order_by(ReviewerEdit.edited_at, ReviewerEdit.id)
    ).scalars():
        latest.setdefault((edit.document_id, edit.segment_no), {})[edit.field_path] = edit.after
    return latest


def _text(values: Mapping[str, FinalValue], path: str) -> str | None:
    value = values.get(path)
    return value if isinstance(value, str) and value else None


def referral_candidates(
    session: Session, *, exclude: uuid.UUID, now: dt.datetime
) -> list[tuple[pa.ReferralCandidate, str]]:
    """Recent referral segments with their reviewed values, newest first, and each state."""
    rows = session.execute(
        select(Extraction, InboundDocument.received_at, InboundDocument.state)
        .join(InboundDocument, InboundDocument.id == Extraction.document_id)
        .where(
            InboundDocument.id != exclude,
            InboundDocument.received_at >= now - CANDIDATE_WINDOW,
        )
        .order_by(InboundDocument.received_at.desc(), Extraction.segment_no)
        .limit(CANDIDATE_SCAN_LIMIT)
    ).all()
    edits = _latest_edits(session, list({r.Extraction.document_id for r in rows}))
    out: list[tuple[pa.ReferralCandidate, str]] = []
    for extraction, received_at, state in rows:
        values = final_values(
            ExtractionResult.model_validate(extraction.result),
            edits.get((extraction.document_id, extraction.segment_no), {}),
        )
        out.append(
            (
                pa.ReferralCandidate(
                    document_id=extraction.document_id,
                    segment_no=extraction.segment_no,
                    given_name=_text(values, "patient.given_name"),
                    family_name=_text(values, "patient.family_name"),
                    member_id=_text(values, "coverage.member_id"),
                    referrer_npi=_text(values, "referrer.npi"),
                    received_at=received_at,
                ),
                state,
            )
        )
    return out


def _candidate_view(
    candidate: pa.ReferralCandidate, state: str, suggestion: pa.LinkSuggestion | None
) -> dict[str, Any]:
    name = " ".join(p for p in (candidate.given_name, candidate.family_name) if p) or None
    return {
        "document_id": str(candidate.document_id),
        "segment_no": candidate.segment_no,
        "patient_name": name,
        "member_id": candidate.member_id,
        "received_at": candidate.received_at.isoformat(),
        "state": state,
        "score": suggestion.score if suggestion else 0.0,
        "reasons": [r.value for r in suggestion.reasons] if suggestion else [],
        "strong": suggestion.strong if suggestion else False,
    }


def _candidates(
    det: pa.Determination, pool: Sequence[tuple[pa.ReferralCandidate, str]]
) -> list[dict[str, Any]]:
    states = {(c.document_id, c.segment_no): s for c, s in pool}
    suggestions = pa.suggest_links(det, [c for c, _ in pool])
    shown = [
        _candidate_view(s.candidate, states[(s.candidate.document_id, s.candidate.segment_no)], s)
        for s in suggestions
    ]
    suggested = {(s.candidate.document_id, s.candidate.segment_no) for s in suggestions}
    for candidate, state in pool:
        if len(shown) >= CANDIDATES_SHOWN:
            break
        if (candidate.document_id, candidate.segment_no) not in suggested:
            shown.append(_candidate_view(candidate, state, None))
    return shown[:CANDIDATES_SHOWN]


def _linked_to(session: Session, document_id: uuid.UUID) -> dict[int, list[PriorAuthDetermination]]:
    by_segment: dict[int, list[PriorAuthDetermination]] = {}
    for row in session.execute(
        select(PriorAuthDetermination)
        .where(PriorAuthDetermination.linked_document_id == document_id)
        .order_by(PriorAuthDetermination.linked_at.desc())
    ).scalars():
        assert row.linked_segment_no is not None  # noqa: S101  (link_complete)
        by_segment.setdefault(row.linked_segment_no, []).append(row)
    return by_segment


def prior_auth_view(
    session: Session, document_id: uuid.UUID, *, now: dt.datetime
) -> dict[str, Any]:
    """Checklists for referral segments, parsed determinations with link options. PHI."""
    _document(session, document_id)
    edits = _edits(session, document_id)
    doc_types = _segment_doc_types(session, document_id)
    linked = _linked_to(session, document_id)

    referrals = []
    for extraction in _extractions(session, document_id):
        seg = extraction.segment_no
        segment_edits = edits.get(seg, {})
        values = final_values(ExtractionResult.model_validate(extraction.result), segment_edits)
        determinations = linked.get(seg, [])
        latest = (
            pa.Determination.model_validate(determinations[0].result) if determinations else None
        )
        entries = pa.build_checklist(
            values,
            attachments=doc_types.get(seg, set()),
            invalid_paths=_invalid_paths(extraction, segment_edits),
            determination=latest,
        )
        referrals.append(
            {
                "segment_no": seg,
                "rules_version": pa.RULES_VERSION,
                "ready": pa.ready_to_submit(entries),
                "checklist": [
                    {
                        "item": e.item.value,
                        "level": e.level.value,
                        "status": e.status.value,
                        "label": e.label,
                        "hint": e.hint,
                    }
                    for e in entries
                ],
                "determinations": [
                    {
                        "document_id": str(row.document_id),
                        "segment_no": row.segment_no,
                        "outcome": row.outcome,
                        "reference_number": row.result.get("reference_number", {}).get("value"),
                        "linked_at": row.linked_at.isoformat() if row.linked_at else None,
                    }
                    for row in determinations
                ],
            }
        )

    rows = list(
        session.execute(
            select(PriorAuthDetermination)
            .where(PriorAuthDetermination.document_id == document_id)
            .order_by(PriorAuthDetermination.segment_no)
        ).scalars()
    )
    pool = referral_candidates(session, exclude=document_id, now=now) if rows else []
    parsed = []
    for row in rows:
        det = pa.Determination.model_validate(row.result)
        parsed.append(
            {
                "segment_no": row.segment_no,
                "parser_version": row.parser_version,
                "fields": _determination_fields(det),
                "link": _link(row),
                "candidates": _candidates(det, pool),
            }
        )
    return {
        "document_id": str(document_id),
        "referrals": referrals,
        "determinations": parsed,
    }


# --------------------------------------------------------------------------- link


def _determination_row(
    session: Session, document_id: uuid.UUID, segment_no: int
) -> PriorAuthDetermination:
    row = session.execute(
        select(PriorAuthDetermination)
        .where(
            PriorAuthDetermination.document_id == document_id,
            PriorAuthDetermination.segment_no == segment_no,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise ReviewError("not_found")
    return row


def link_determination(
    session: Session,
    *,
    document_id: uuid.UUID,
    segment_no: int,
    referral_document_id: uuid.UUID,
    referral_segment_no: int,
    actor: str,
    now: dt.datetime,
) -> dict[str, Any]:
    """Link a determination segment to a referral segment. Relinking moves the link."""
    row = _determination_row(session, document_id, segment_no)
    if referral_document_id == document_id:
        raise ReviewError("self_link")
    target = session.execute(
        select(Extraction.document_id).where(
            and_(
                Extraction.document_id == referral_document_id,
                Extraction.segment_no == referral_segment_no,
            )
        )
    ).first()
    if target is None:
        raise ReviewError("referral_not_found")
    unchanged = (
        row.linked_document_id == referral_document_id
        and row.linked_segment_no == referral_segment_no
    )
    if not unchanged:
        row.linked_document_id = referral_document_id
        row.linked_segment_no = referral_segment_no
        row.linked_by = actor
        row.linked_at = now
        row.updated_at = now
        record_event(
            session,
            actor=actor,
            action="prior_auth.linked",
            object_ref=object_ref("inbound_document", document_id),
            detail={
                "segment_no": segment_no,
                "linked_document": str(referral_document_id),
                "linked_segment_no": referral_segment_no,
                "outcome": row.outcome or "unknown",
            },
            now=now,
        )
    link = _link(row)
    assert link is not None  # noqa: S101  (just set)
    return link


def unlink_determination(
    session: Session, *, document_id: uuid.UUID, segment_no: int, actor: str, now: dt.datetime
) -> None:
    """Remove a determination's link (a no-op when there is none)."""
    row = _determination_row(session, document_id, segment_no)
    if row.linked_document_id is None:
        return
    previous, previous_segment = row.linked_document_id, row.linked_segment_no
    row.linked_document_id = row.linked_segment_no = row.linked_by = row.linked_at = None
    row.updated_at = now
    record_event(
        session,
        actor=actor,
        action="prior_auth.unlinked",
        object_ref=object_ref("inbound_document", document_id),
        detail={
            "segment_no": segment_no,
            "linked_document": str(previous),
            "linked_segment_no": previous_segment or 0,
        },
        now=now,
    )
