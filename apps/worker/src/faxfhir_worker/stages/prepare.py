"""Prepare stage (PRD F2): split pages, rotate, deskew, score quality, write thumbnails.

Idempotent by construction:

* The document row is locked (``FOR UPDATE``) and the stage acts only on
  ``RECEIVED``; on a retry after the state already moved, it does nothing.
* Page images and thumbnails use content-addressed keys and ``put if absent``.
* Page rows are upserted on ``(document_id, page_no)``.

Routing:

* Readable, every non-blank page above the quality threshold: ``PREPARED`` and
  the ``classify`` job is enqueued.
* Too many pages, unreadable file, or any non-blank page that needs a re-fax:
  ``NEEDS_ATTENTION`` with a reason code. These are deterministic outcomes, not
  errors, so the job succeeds and is never retried.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from faxfhir_core.ingest import sha256_hex
from faxfhir_core.providers import ObjectStore
from faxfhir_core.state import DocumentState
from faxfhir_core.storage_keys import page_image_key, thumbnail_key
from faxfhir_platform.db.models import InboundDocument, Page
from faxfhir_platform.documents import transition
from faxfhir_platform.queue import ClaimedJob, enqueue
from faxfhir_platform.retention import lock_page_files
from faxfhir_worker.imaging import (
    PreparedPage,
    TooManyPagesError,
    UnreadableDocumentError,
    load_pages,
    prepare_page,
    thumbnail,
    to_png,
)
from faxfhir_worker.steps import refax_needed

STAGE = "prepare"
STAGE_VERSION = "1"
NEXT_STAGE = "classify"
NEXT_STAGE_VERSION = "1"
ACTOR = "system:worker:prepare"


class PrepareStage:
    def __init__(self, store: ObjectStore) -> None:
        self.store = store

    def __call__(self, session: Session, job: ClaimedJob) -> None:
        doc = session.execute(
            select(InboundDocument).where(InboundDocument.id == job.document_id).with_for_update()
        ).scalar_one()
        if doc.state != DocumentState.RECEIVED.value:
            return  # already prepared (or routed) by an earlier attempt

        original = self.store.get(key=doc.storage_key)
        try:
            images = load_pages(original, doc.content_type)
        except TooManyPagesError:
            self._attention(session, doc, "too_many_pages")
            return
        except UnreadableDocumentError:
            self._attention(session, doc, "unreadable")
            return

        prepared = [prepare_page(index, image) for index, image in enumerate(images, start=1)]
        lock_page_files(session, exclusive=False)
        for page in prepared:
            self._store_page(session, doc, page)
        doc.page_count = len(prepared)
        session.flush()

        if refax_needed([p.metrics.needs_refax for p in prepared if not p.metrics.blank]):
            self._attention(session, doc, "needs_refax")
            return
        if all(p.metrics.blank for p in prepared):
            self._attention(session, doc, "blank_document")
            return

        transition(
            session,
            document_id=doc.id,
            current=DocumentState.RECEIVED,
            target=DocumentState.PREPARED,
            expected_version=doc.state_version,
            actor=ACTOR,
        )
        enqueue(
            session,
            document_id=doc.id,
            stage=NEXT_STAGE,
            stage_version=NEXT_STAGE_VERSION,
        )

    def _store_page(self, session: Session, doc: InboundDocument, page: PreparedPage) -> None:
        png = to_png(page.image)
        digest = sha256_hex(png)
        image_key = page_image_key(digest)
        thumb_key = thumbnail_key(digest)
        self.store_once(image_key, png)
        self.store_once(thumb_key, to_png(thumbnail(page.image)))

        values = {
            "sha256": digest,
            "image_key": image_key,
            "thumb_key": thumb_key,
            "quality_score": page.metrics.quality_score,
            "needs_refax": page.metrics.needs_refax,
            "rotation_degrees": page.metrics.rotation_degrees,
            "skew_degrees": page.metrics.skew_degrees,
        }
        stmt = insert(Page).values(document_id=doc.id, page_no=page.page_no, **values)
        session.execute(
            stmt.on_conflict_do_update(index_elements=["document_id", "page_no"], set_=values)
        )

    def store_once(self, key: str, data: bytes) -> None:
        if not self.store.exists(key=key):
            self.store.put(key=key, data=data, content_type="image/png")

    def _attention(self, session: Session, doc: InboundDocument, reason: str) -> None:
        transition(
            session,
            document_id=doc.id,
            current=DocumentState.RECEIVED,
            target=DocumentState.NEEDS_ATTENTION,
            expected_version=doc.state_version,
            actor=ACTOR,
            reason_code=reason,
        )
