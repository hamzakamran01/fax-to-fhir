"""Classify stage (PRD F3): OCR every page, label pages, split the packet.

Idempotent by construction:

* The document row is locked and the stage acts only on ``PREPARED``.
* OCR goes through the page-hash cache, and model answers through replay or
  recording when configured, so a retry costs nothing extra.
* Page labels are plain column updates keyed by ``(document_id, page_no)``.

Routing:

* At least one referral segment: ``CLASSIFIED`` and the ``extract`` job is enqueued.
* No referral in the packet: ``NEEDS_ATTENTION`` with ``no_referral``, so a person
  files the refill, records request or prior auth decision.

Model or OCR failures raise; the runner retries and finally dead-letters the job.
Logs carry ids, counts and token totals only.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from faxfhir_core.providers import LLMProvider, ObjectStore, OCRPage, PageImage
from faxfhir_core.state import DocumentState
from faxfhir_platform.db.models import InboundDocument, Page
from faxfhir_platform.documents import transition
from faxfhir_platform.ocr import CachedOCR
from faxfhir_platform.queue import ClaimedJob, enqueue
from faxfhir_platform.telemetry import record_model_usage
from faxfhir_worker.steps import classify_packet

STAGE = "classify"
STAGE_VERSION = "1"
NEXT_STAGE = "extract"
NEXT_STAGE_VERSION = "1"
ACTOR = "system:worker:classify"

log = logging.getLogger("faxfhir.worker.classify")


class ClassifyStage:
    def __init__(self, store: ObjectStore, ocr: CachedOCR, llm: LLMProvider) -> None:
        self.store = store
        self.ocr = ocr
        self.llm = llm

    def __call__(self, session: Session, job: ClaimedJob) -> None:
        doc = session.execute(
            select(InboundDocument).where(InboundDocument.id == job.document_id).with_for_update()
        ).scalar_one()
        if doc.state != DocumentState.PREPARED.value:
            return

        pages = list(
            session.execute(
                select(Page).where(Page.document_id == doc.id).order_by(Page.page_no)
            ).scalars()
        )
        images: list[PageImage] = []
        recognized: list[OCRPage] = []
        for page in pages:
            png = self.store.get(key=page.image_key)
            images.append(PageImage(page=page.page_no, png=png))
            recognized.append(self.ocr.recognize(page=page.page_no, png=png))
            page.ocr_key = self.ocr.key_for(png)

        packet = classify_packet(self.llm, images, recognized)
        usage = packet.usage
        record_model_usage(
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_usd=usage.cost_usd,
        )
        labels = {label.page: label for label in packet.labels.pages}
        for page in pages:
            label = labels[page.page_no]
            page.doc_type = label.doc_type.value
            page.doc_type_confidence = label.confidence
            page.segment_no = packet.page_segments[page.page_no]
        session.flush()

        referrals = len(packet.referral_segments)
        log.info(
            "classified",
            extra={
                "document_id": str(doc.id),
                "pages": len(pages),
                "segments": len(packet.segments),
                "referral_segments": referrals,
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
            },
        )
        if referrals == 0:
            transition(
                session,
                document_id=doc.id,
                current=DocumentState.PREPARED,
                target=DocumentState.NEEDS_ATTENTION,
                expected_version=doc.state_version,
                actor=ACTOR,
                reason_code="no_referral",
            )
            return
        transition(
            session,
            document_id=doc.id,
            current=DocumentState.PREPARED,
            target=DocumentState.CLASSIFIED,
            expected_version=doc.state_version,
            actor=ACTOR,
        )
        enqueue(session, document_id=doc.id, stage=NEXT_STAGE, stage_version=NEXT_STAGE_VERSION)
