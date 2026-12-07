"""Match stage (PRD F7): is each referral about a patient the EHR already has?

Runs after validate and before route, on ``VALIDATED`` documents; the document
state does not change here. Per extraction segment it searches the FHIR server
for candidates (:mod:`faxfhir_core.patient_search`), scores them
(:mod:`faxfhir_core.matching`) and stores one ``patient_matches`` row. Then it
enqueues route, which turns ``possible_duplicate`` and ``insufficient_data`` into
``NEEDS_ATTENTION``.

Guarantees:

* Read-only against the EHR. A match never links anything by itself: the
  bundle builder references an existing Patient only after a human approves.
* Idempotent: the document row is locked, segments that already have a row are
  skipped, and enqueueing route is a no-op when the job exists.
* Fails loud: if the FHIR server is unreachable the job fails and retries with
  backoff. It never records ``new`` because a search could not run.
* No PHI is stored or logged: rows hold FHIR ids and similarity scores.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from faxfhir_core.matching import MatchDecision, MatchResult, match_patient
from faxfhir_core.patient_search import (
    candidate_queries,
    facts_from_extraction,
    is_searchable,
    merge_search_pages,
)
from faxfhir_core.providers import FHIRAdapter
from faxfhir_core.schemas import ExtractionResult
from faxfhir_core.state import DocumentState
from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.models import Extraction, InboundDocument, PatientMatch
from faxfhir_platform.queue import ClaimedJob, enqueue

STAGE = "match"
STAGE_VERSION = "1"
MATCHER_VERSION = "1"
"""Bump when scoring, thresholds or blocking change, and record the eval delta."""
NEXT_STAGE = "route"
NEXT_STAGE_VERSION = "1"
ACTOR = "system:worker:match"

log = logging.getLogger("faxfhir.worker.match")


def _candidates_json(result: MatchResult) -> list[dict[str, Any]]:
    return [
        {"fhir_id": s.fhir_id, "score": s.total, "features": s.features} for s in result.candidates
    ]


class MatchStage:
    def __init__(self, fhir: FHIRAdapter) -> None:
        self.fhir = fhir

    def _match_segment(self, document: InboundDocument, row: Extraction) -> PatientMatch:
        facts = facts_from_extraction(ExtractionResult.model_validate(row.result))
        base = {
            "document_id": document.id,
            "segment_no": row.segment_no,
            "matcher_version": MATCHER_VERSION,
            "fhir_server": self.fhir.name,
        }
        if not is_searchable(facts):
            return PatientMatch(
                **base,
                decision=MatchDecision.INSUFFICIENT_DATA.value,
                candidates=[],
                candidate_count=0,
                query_count=0,
                search_truncated=False,
            )
        pages = [list(self.fhir.search("Patient", q)) for q in candidate_queries(facts)]
        outcome = merge_search_pages(pages, query_member_id=facts.member_id)
        result = match_patient(facts, outcome.candidates)
        return PatientMatch(
            **base,
            decision=result.decision.value,
            best_fhir_id=result.best.fhir_id if result.best else None,
            best_score=result.best.total if result.best else None,
            candidates=_candidates_json(result),
            candidate_count=len(result.candidates),
            query_count=outcome.queries,
            search_truncated=outcome.truncated,
        )

    def __call__(self, session: Session, job: ClaimedJob) -> None:
        doc = session.execute(
            select(InboundDocument).where(InboundDocument.id == job.document_id).with_for_update()
        ).scalar_one()
        if doc.state != DocumentState.VALIDATED.value:
            return

        done = set(
            session.execute(
                select(PatientMatch.segment_no).where(PatientMatch.document_id == doc.id)
            ).scalars()
        )
        rows = session.execute(
            select(Extraction)
            .where(Extraction.document_id == doc.id)
            .order_by(Extraction.segment_no)
        ).scalars()
        for row in rows:
            if row.segment_no in done:
                continue
            match = self._match_segment(doc, row)
            session.add(match)
            record_event(
                session,
                actor=ACTOR,
                action="patient_match.decided",
                object_ref=object_ref("document", doc.id),
                payload={"segment_no": row.segment_no, "candidates": match.candidates},
                detail={
                    "stage": STAGE,
                    "stage_version": STAGE_VERSION,
                    "reason_code": match.decision,
                    "count": match.candidate_count,
                },
            )
            log.info(
                "patient matched",
                extra={
                    "document_id": str(doc.id),
                    "segment_no": row.segment_no,
                    "decision": match.decision,
                    "count": match.candidate_count,
                    "truncated": match.search_truncated,
                },
            )
        session.flush()
        enqueue(session, document_id=doc.id, stage=NEXT_STAGE, stage_version=NEXT_STAGE_VERSION)
