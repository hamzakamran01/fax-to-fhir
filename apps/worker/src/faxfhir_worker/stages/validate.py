"""Validate stage (PRD F5): run deterministic validators over every extraction.

Idempotent: the document row is locked and the stage acts only on ``EXTRACTED``;
the validation JSON is a plain column update per extraction row. Validators never
reject an extraction: they record a status per field for the router (F6).

The ICD-10-CM code set and the NPPES lookup are injected (see
:func:`faxfhir_worker.references.load_icd10_codes` and ``build_npi_registry``);
without them those checks are ``not_checked``.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable, Collection

from sqlalchemy import select
from sqlalchemy.orm import Session

from faxfhir_core.providers import ObjectStore, OCRPage
from faxfhir_core.schemas import ExtractionResult
from faxfhir_core.second_read import from_json
from faxfhir_core.state import DocumentState
from faxfhir_core.validation import (
    NpiRegistryCheck,
    inputs_to_json,
    status_counts,
    validate_extraction,
)
from faxfhir_platform.db.models import Extraction, InboundDocument, Page
from faxfhir_platform.documents import transition
from faxfhir_platform.ocr.cache import page_from_json
from faxfhir_platform.queue import ClaimedJob, enqueue

STAGE = "validate"
STAGE_VERSION = "1"
NEXT_STAGE = "match"
NEXT_STAGE_VERSION = "1"
ACTOR = "system:worker:validate"

log = logging.getLogger("faxfhir.worker.validate")


class ValidateStage:
    def __init__(
        self,
        store: ObjectStore,
        *,
        icd10_codes: Collection[str] | None = None,
        npi_registry: NpiRegistryCheck | None = None,
        today: Callable[[], dt.date] = lambda: dt.datetime.now(dt.UTC).date(),
    ) -> None:
        self.store = store
        self.icd10_codes = icd10_codes
        self.npi_registry = npi_registry
        self.today = today

    def __call__(self, session: Session, job: ClaimedJob) -> None:
        doc = session.execute(
            select(InboundDocument).where(InboundDocument.id == job.document_id).with_for_update()
        ).scalar_one()
        if doc.state != DocumentState.EXTRACTED.value:
            return

        ocr: dict[int, OCRPage] = {}
        for page in session.execute(select(Page).where(Page.document_id == doc.id)).scalars():
            if page.ocr_key is not None:
                ocr[page.page_no] = page_from_json(
                    self.store.get(key=page.ocr_key), page=page.page_no
                )

        rows = session.execute(select(Extraction).where(Extraction.document_id == doc.id)).scalars()
        for row in rows:
            result = ExtractionResult.model_validate(row.result)
            inputs = validate_extraction(
                result,
                ocr_pages=ocr,
                today=self.today(),
                icd10_codes=self.icd10_codes,
                npi_registry=self.npi_registry,
                second_read=from_json(row.second_read),
            )
            row.validation = inputs_to_json(inputs)
            log.info(
                "validated",
                extra={
                    "document_id": str(doc.id),
                    "segment_no": row.segment_no,
                    **{f"status_{k}": v for k, v in status_counts(inputs).items()},
                },
            )
        session.flush()

        transition(
            session,
            document_id=doc.id,
            current=DocumentState.EXTRACTED,
            target=DocumentState.VALIDATED,
            expected_version=doc.state_version,
            actor=ACTOR,
        )
        enqueue(session, document_id=doc.id, stage=NEXT_STAGE, stage_version=NEXT_STAGE_VERSION)
