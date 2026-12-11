"""Operations metrics for the intake team (PRD F16). Counts, rates and durations only.

Definitions (all over documents *received* since ``since`` unless noted):

- **volume by day**: documents received, approved and rejected per UTC day
  (approved and rejected count by the day of the decision).
- **turnaround**: received to decision (approved or rejected), and received to
  written in the EHR; median and p90.
- **auto-draft rate**: of documents that reached review, the share the pipeline
  drafted without routing to NEEDS_ATTENTION (``attention_reason`` is set once on
  that route and never cleared).
- **field edit rate**: in approved referrals, fields a reviewer changed divided by
  fields the model filled (plus fields a reviewer filled that the model left empty).
- **urgent backlog**: right now (not windowed), open urgent and stat documents in
  the review queue, how many are past their SLA, and the age of the oldest.

No field values leave this module; edit rate compares paths, not values.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import Any

from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from faxfhir_core.review import extracted_values
from faxfhir_core.schemas import ExtractionResult
from faxfhir_core.state import DocumentState as S
from faxfhir_platform.db.models import Extraction, FhirWrite, InboundDocument, ReviewerEdit

REVIEWED = (
    S.READY_FOR_REVIEW,
    S.NEEDS_ATTENTION,
    S.APPROVED,
    S.REJECTED,
    S.WRITING,
    S.WRITTEN,
    S.WRITE_FAILED,
)
APPROVED = (S.APPROVED, S.WRITING, S.WRITTEN, S.WRITE_FAILED)
OPEN = (S.READY_FOR_REVIEW, S.NEEDS_ATTENTION)
URGENT = ("urgent", "stat")


def _values(states: Iterable[S]) -> list[str]:
    return [s.value for s in states]


def _ms(value: Any) -> int | None:
    return None if value is None else round(float(value))


def _rate(part: int, whole: int) -> float | None:
    return None if whole == 0 else round(part / whole, 4)


def _percentiles(session: Session, millis: Any, *where: Any) -> dict[str, Any]:
    row = session.execute(
        select(
            func.count().label("n"),
            func.percentile_cont(0.5).within_group(millis).label("p50"),
            func.percentile_cont(0.9).within_group(millis).label("p90"),
        ).where(*where)
    ).one()
    return {"count": row.n, "p50_ms": _ms(row.p50), "p90_ms": _ms(row.p90)}


def _volume(session: Session, since: dt.datetime, now: dt.datetime) -> list[dict[str, Any]]:
    received_day = cast(func.timezone("UTC", InboundDocument.received_at), Date)
    decided_day = cast(func.timezone("UTC", InboundDocument.reviewed_at), Date)
    received: dict[dt.date, int] = dict(
        session.execute(
            select(received_day, func.count())
            .where(InboundDocument.received_at >= since)
            .group_by(received_day)
        ).all()
    )
    approved: dict[dt.date, int] = {}
    rejected: dict[dt.date, int] = {}
    for day, state, n in session.execute(
        select(decided_day, InboundDocument.state, func.count())
        .where(
            InboundDocument.reviewed_at >= since,
            InboundDocument.state.in_(_values((*APPROVED, S.REJECTED))),
        )
        .group_by(decided_day, InboundDocument.state)
    ).all():
        target = rejected if state == S.REJECTED.value else approved
        target[day] = target.get(day, 0) + n
    days = []
    day = since.astimezone(dt.UTC).date()
    while day <= now.astimezone(dt.UTC).date():
        days.append(
            {
                "date": day.isoformat(),
                "received": received.get(day, 0),
                "approved": approved.get(day, 0),
                "rejected": rejected.get(day, 0),
            }
        )
        day += dt.timedelta(days=1)
    return days


def _edit_rate(session: Session, since: dt.datetime) -> dict[str, Any]:
    approved_ids = select(InboundDocument.id).where(
        InboundDocument.received_at >= since,
        InboundDocument.state.in_(_values(APPROVED)),
    )
    filled: set[tuple[Any, int, str]] = set()
    for row in session.execute(
        select(Extraction.document_id, Extraction.segment_no, Extraction.result).where(
            Extraction.document_id.in_(approved_ids)
        )
    ):
        values = extracted_values(ExtractionResult.model_validate(row.result))
        filled.update(
            (row.document_id, row.segment_no, path) for path, v in values.items() if v is not None
        )
    edited: set[tuple[Any, int, str]] = set(
        session.execute(
            select(ReviewerEdit.document_id, ReviewerEdit.segment_no, ReviewerEdit.field_path)
            .where(ReviewerEdit.document_id.in_(approved_ids))
            .distinct()
        ).all()
    )
    fields = len(filled | edited)
    documents = len({key[0] for key in filled | edited})
    edited_documents = len({key[0] for key in edited})
    return {
        "approved_documents": documents,
        "fields": fields,
        "edited_fields": len(edited),
        "field_edit_rate": _rate(len(edited), fields),
        "documents_with_edits_rate": _rate(edited_documents, documents),
    }


def _backlog(session: Session, now: dt.datetime) -> dict[str, Any]:
    open_ = InboundDocument.state.in_(_values(OPEN))
    urgent = InboundDocument.priority.in_(URGENT)
    row = session.execute(
        select(
            func.count().label("open"),
            func.count().filter(urgent).label("urgent"),
            func.count().filter(urgent, InboundDocument.sla_due_at < now).label("overdue"),
            func.min(InboundDocument.received_at).filter(urgent).label("oldest"),
            func.count().filter(InboundDocument.sla_due_at < now).label("all_overdue"),
        ).where(open_)
    ).one()
    oldest = row.oldest
    return {
        "open": row.open,
        "open_overdue": row.all_overdue,
        "urgent_open": row.urgent,
        "urgent_overdue": row.overdue,
        "oldest_urgent_age_minutes": None
        if oldest is None
        else max(0, int((now - oldest).total_seconds() // 60)),
    }


def operations_metrics(session: Session, *, since: dt.datetime, now: dt.datetime) -> dict[str, Any]:
    in_window = InboundDocument.received_at >= since
    reached = session.execute(
        select(
            func.count().label("reached"),
            func.count().filter(InboundDocument.attention_reason.is_(None)).label("auto"),
        ).where(in_window, InboundDocument.state.in_(_values(REVIEWED)))
    ).one()
    to_decision = (
        func.extract("epoch", InboundDocument.reviewed_at - InboundDocument.received_at) * 1000
    )
    to_written = func.extract("epoch", FhirWrite.written_at - InboundDocument.received_at) * 1000
    written = _percentiles(
        session,
        to_written,
        in_window,
        FhirWrite.document_id == InboundDocument.id,
        FhirWrite.state == "written",
    )
    return {
        "since": since.isoformat(),
        "now": now.isoformat(),
        "volume_by_day": _volume(session, since, now),
        "turnaround": {
            "received_to_decision": _percentiles(
                session,
                to_decision,
                in_window,
                InboundDocument.reviewed_at.is_not(None),
                InboundDocument.state.in_(_values((*APPROVED, S.REJECTED))),
            ),
            "received_to_written": written,
        },
        "auto_draft": {
            "reached_review": reached.reached,
            "auto_drafted": reached.auto,
            "rate": _rate(reached.auto, reached.reached),
        },
        "edits": _edit_rate(session, since),
        "backlog": _backlog(session, now),
    }
