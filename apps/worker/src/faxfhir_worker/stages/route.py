"""Route stage (PRD F6): confidence, review flags, priority and SLA for a validated document.

Idempotent: the document row is locked and the stage acts only on ``VALIDATED``.
Routing never approves anything. It moves the document to ``READY_FOR_REVIEW``
or ``NEEDS_ATTENTION`` and stores why, so the review UI can explain every flag.

Stored on the document: ``priority``, ``sla_due_at`` and ``routing`` (reason codes,
thresholds version and per-field assessments, no values).
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from faxfhir_core.matching import MatchDecision
from faxfhir_core.routing import PacketDecision, SegmentInput, route_packet
from faxfhir_core.schemas import DocType, ExtractionResult
from faxfhir_core.state import DocumentState
from faxfhir_core.validation import inputs_from_json
from faxfhir_platform.db.models import Extraction, InboundDocument, Page, PatientMatch
from faxfhir_platform.documents import transition
from faxfhir_platform.queue import ClaimedJob

STAGE = "route"
STAGE_VERSION = "1"
ACTOR = "system:worker:route"
ROUTING_FORMAT = 1

log = logging.getLogger("faxfhir.worker.route")


class MissingValidationError(RuntimeError):
    """An extraction has no validation yet (validate did not finish for it)."""


class MissingMatchError(RuntimeError):
    """An extraction has no patient match yet (match did not finish for it)."""


def decision_to_json(decision: PacketDecision) -> dict[str, Any]:
    return {
        "format": ROUTING_FORMAT,
        "target": decision.target.value,
        "reasons": list(decision.reasons),
        "thresholds_version": decision.thresholds_version,
        "segments": [
            {
                "segment_no": n,
                "target": d.target.value,
                "fields": [
                    {
                        "path": a.field_path,
                        "confidence": a.confidence,
                        "critical": a.critical,
                        "highlight": a.highlight,
                        "reason": a.reason,
                    }
                    for a in d.fields
                ],
            }
            for n, d in decision.segments
        ],
    }


class RouteStage:
    def __call__(self, session: Session, job: ClaimedJob) -> None:
        doc = session.execute(
            select(InboundDocument).where(InboundDocument.id == job.document_id).with_for_update()
        ).scalar_one()
        if doc.state != DocumentState.VALIDATED.value:
            return

        pages = list(session.execute(select(Page).where(Page.document_id == doc.id)).scalars())
        referral_confidences = [
            p.doc_type_confidence
            for p in pages
            if p.doc_type == DocType.REFERRAL_FORM.value and p.doc_type_confidence is not None
        ]
        matches = {
            m.segment_no: MatchDecision(m.decision)
            for m in session.execute(
                select(PatientMatch).where(PatientMatch.document_id == doc.id)
            ).scalars()
        }
        segments: list[SegmentInput] = []
        rows = session.execute(
            select(Extraction)
            .where(Extraction.document_id == doc.id)
            .order_by(Extraction.segment_no)
        ).scalars()
        for row in rows:
            if row.validation is None:
                raise MissingValidationError("extraction without validation")
            if row.segment_no not in matches:
                raise MissingMatchError("extraction without patient match")
            result = ExtractionResult.model_validate(row.result)
            segments.append(
                SegmentInput(
                    segment_no=row.segment_no,
                    fields=inputs_from_json(row.validation),
                    priority=result.referral.priority.value,
                    match_decision=matches[row.segment_no],
                )
            )

        decision = route_packet(
            segments,
            received_at=doc.received_at,
            classification_confidence=min(referral_confidences, default=None),
            needs_refax=any(p.needs_refax for p in pages),
        )
        doc.priority = decision.priority.value
        doc.sla_due_at = decision.sla_due_at
        doc.routing = decision_to_json(decision)
        session.flush()

        reason = (
            _first_blocking(decision) if decision.target is DocumentState.NEEDS_ATTENTION else None
        )
        transition(
            session,
            document_id=doc.id,
            current=DocumentState.VALIDATED,
            target=decision.target,
            expected_version=doc.state_version,
            actor=ACTOR,
            reason_code=reason,
        )
        log.info(
            "routed",
            extra={
                "document_id": str(doc.id),
                "target": decision.target.value,
                "priority": decision.priority.value,
                "segments": len(segments),
                "reasons": len(decision.reasons),
            },
        )


def _first_blocking(decision: PacketDecision) -> str:
    """A short code for ``attention_reason`` (64 chars max), without the segment prefix."""
    for _, d in decision.segments:
        if d.target is DocumentState.NEEDS_ATTENTION and d.reasons:
            return d.reasons[0][:64]
    return "needs_review"
