"""Classify stage (PRD F3): OCR every page, label pages, split the packet.

Idempotent by construction:

* The document row is locked and the stage acts only on ``PREPARED``.
* OCR goes through the page-hash cache, and model answers through replay or
  recording when configured, so a retry costs nothing extra.
* Page labels are plain column updates keyed by ``(document_id, page_no)``.

Routing:

* At least one referral segment: ``CLASSIFIED`` and the ``extract`` job is enqueued.
* A referral page OCR can hardly read is flagged ``needs_refax`` and still extracted.
* No referral in the packet: ``NEEDS_ATTENTION`` with ``no_referral``, so a person
  files the refill or records request; ``prior_auth_decision`` when the packet
  holds payer determinations, which a person links to their referral (F18).

Prior auth determinations are parsed here from the OCR words already in hand
(:func:`faxfhir_core.prior_auth.parse_determination`, no model call) and stored
per segment; a retry replaces the parse and keeps any staff link.

Model or OCR failures raise; the runner retries and finally dead-letters the job.
Logs carry ids, counts and token totals only.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from faxfhir_core.prior_auth import parse_determination
from faxfhir_core.providers import LLMProvider, ObjectStore, OCRPage, PageImage
from faxfhir_core.schemas import DocType
from faxfhir_core.state import DocumentState
from faxfhir_platform.db.models import InboundDocument, Page
from faxfhir_platform.documents import transition
from faxfhir_platform.ocr import CachedOCR
from faxfhir_platform.prior_auth import save_determination
from faxfhir_platform.queue import ClaimedJob, enqueue
from faxfhir_platform.telemetry import record_model_usage
from faxfhir_worker.steps import classify_packet, illegible_pages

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
        by_page = {ocr_page.page: ocr_page for ocr_page in recognized}
        illegible = illegible_pages(packet, recognized)
        for page in pages:
            if page.page_no in illegible:  # still extracted; routing asks a person to look
                page.needs_refax = True
        session.flush()

        decisions = [s for s in packet.segments if s.kind is DocType.PRIOR_AUTH_DECISION]
        for segment in decisions:
            determination = parse_determination([by_page[p] for p in segment.pages])
            save_determination(
                session,
                document_id=doc.id,
                segment_no=segment.number,
                determination=determination,
            )

        referrals = len(packet.referral_segments)
        log.info(
            "classified",
            extra={
                "document_id": str(doc.id),
                "pages": len(pages),
                "segments": len(packet.segments),
                "referral_segments": referrals,
                "illegible_pages": len(illegible),
                "prior_auth_segments": len(decisions),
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
                reason_code="prior_auth_decision" if decisions else "no_referral",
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
