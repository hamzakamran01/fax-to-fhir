"""Extract stage (PRD F4): structured referral data with evidence, per referral segment.

Idempotent by construction:

* The document row is locked and the stage acts only on ``CLASSIFIED``.
* OCR is read from the page-hash cache written by the classify stage.
* Results are upserted on ``(document_id, segment_no)``.

The model fills :class:`~faxfhir_core.extraction_draft.ReferralDraft`; the
deterministic evidence checks in :func:`~faxfhir_core.extraction_draft.draft_to_result`
produce what is stored. Then the document moves to ``EXTRACTED`` and the
``validate`` job is enqueued. Logs carry ids, counts and token totals only.
"""

from __future__ import annotations

import logging
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from faxfhir_core.extraction_draft import PROMPT_ID, PROMPT_VERSION
from faxfhir_core.providers import LLMProvider, ObjectStore, OCRPage, PageImage
from faxfhir_core.schemas import SCHEMA_VERSION, DocType
from faxfhir_core.second_read import Verdict, to_json
from faxfhir_core.state import DocumentState
from faxfhir_platform.db.models import Extraction, InboundDocument, Page
from faxfhir_platform.documents import transition
from faxfhir_platform.ocr.cache import page_from_json
from faxfhir_platform.queue import ClaimedJob, enqueue
from faxfhir_platform.telemetry import record_model_usage
from faxfhir_worker.steps import extract_segment

STAGE = "extract"
STAGE_VERSION = "1"
NEXT_STAGE = "validate"
NEXT_STAGE_VERSION = "1"
ACTOR = "system:worker:extract"

log = logging.getLogger("faxfhir.worker.extract")


class MissingOCRError(RuntimeError):
    """A segment page has no cached OCR (classify did not finish for it)."""


class ExtractStage:
    def __init__(self, store: ObjectStore, llm: LLMProvider, *, second_read: bool = False) -> None:
        self.store = store
        self.llm = llm
        self.second_read = second_read

    def __call__(self, session: Session, job: ClaimedJob) -> None:
        doc = session.execute(
            select(InboundDocument).where(InboundDocument.id == job.document_id).with_for_update()
        ).scalar_one()
        if doc.state != DocumentState.CLASSIFIED.value:
            return

        pages = list(
            session.execute(
                select(Page).where(Page.document_id == doc.id).order_by(Page.page_no)
            ).scalars()
        )
        referral_segments = sorted(
            {
                p.segment_no
                for p in pages
                if p.segment_no is not None and p.doc_type == DocType.REFERRAL_FORM.value
            }
        )
        for segment_no in referral_segments:
            segment_pages = [p for p in pages if p.segment_no == segment_no]
            self._extract_segment(session, doc, segment_no, segment_pages)

        transition(
            session,
            document_id=doc.id,
            current=DocumentState.CLASSIFIED,
            target=DocumentState.EXTRACTED,
            expected_version=doc.state_version,
            actor=ACTOR,
        )
        enqueue(session, document_id=doc.id, stage=NEXT_STAGE, stage_version=NEXT_STAGE_VERSION)

    def _extract_segment(
        self, session: Session, doc: InboundDocument, segment_no: int, pages: list[Page]
    ) -> None:
        images: list[PageImage] = []
        recognized: dict[int, OCRPage] = {}
        for page in pages:
            if page.ocr_key is None:
                raise MissingOCRError("segment page without OCR")
            images.append(PageImage(page=page.page_no, png=self.store.get(key=page.image_key)))
            recognized[page.page_no] = page_from_json(
                self.store.get(key=page.ocr_key), page=page.page_no
            )

        labels = {p.page_no: DocType(p.doc_type) for p in pages if p.doc_type is not None}
        extracted = extract_segment(
            self.llm, images, recognized, labels, second_read=self.second_read
        )
        result, usage = extracted.result, extracted.usage
        record_model_usage(
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_usd=usage.cost_usd,
        )
        outcome_counts = extracted.outcome_counts
        verdicts = extracted.second_read

        values = {
            "schema_version": SCHEMA_VERSION,
            "prompt_id": PROMPT_ID,
            "prompt_version": PROMPT_VERSION,
            "provider": self.llm.name,
            "model": usage.model,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cost_usd": Decimal(str(usage.cost_usd)),
            "latency_ms": usage.latency_ms,
            "result": result.model_dump(mode="json"),
            "checks": outcome_counts,
            "second_read": None if verdicts is None else to_json(verdicts),
        }
        stmt = insert(Extraction).values(document_id=doc.id, segment_no=segment_no, **values)
        session.execute(
            stmt.on_conflict_do_update(index_elements=["document_id", "segment_no"], set_=values)
        )
        log.info(
            "extracted",
            extra={
                "document_id": str(doc.id),
                "segment_no": segment_no,
                "pages": len(pages),
                "missing_critical": len(result.missing),
                **{f"fields_{k}": v for k, v in outcome_counts.items()},
                "readers_differ": sum(
                    v.verdict is Verdict.DIFFERS for v in (verdicts or {}).values()
                ),
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
            },
        )
