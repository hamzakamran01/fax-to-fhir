"""Retention deletes what a finished fax no longer needs, and nothing else (ADR 0031)."""

from __future__ import annotations

import datetime as dt
import threading
import uuid

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_core.ids import uuid7
from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import (
    AuditEvent,
    Extraction,
    FhirWrite,
    InboundDocument,
    Page,
    PatientConfirmation,
    PatientMatch,
    ReviewerEdit,
)
from faxfhir_platform.retention import (
    RetentionPolicy,
    RetentionSweep,
    lock_page_files,
    purge_document,
)
from faxfhir_platform.review import ReviewError, original_object, review_detail
from faxfhir_platform.storage import InMemoryObjectStore

from .review_seed import seed

pytestmark = pytest.mark.integration

NOW = dt.datetime.now(dt.UTC)
POLICY = RetentionPolicy(working_days=30)
Factory = sessionmaker[Session]


def finished(
    factory: Factory,
    store: InMemoryObjectStore,
    *,
    state: str = "WRITTEN",
    days_ago: int = 31,
    page_sha: str | None = None,
) -> uuid.UUID:
    """One finished document with a page, its files, values, an edit, a write and an SMS."""
    with session_scope(factory) as session:
        doc_id = seed(session, store, state=state)
        sha = page_sha or uuid.uuid4().hex * 2
        keys = {"image_key": f"pages/{sha}", "thumb_key": f"thumbs/{sha}", "ocr_key": f"ocr/{sha}"}
        for key in keys.values():
            store.put(key=key, data=b"x", content_type="image/png")
        when = NOW - dt.timedelta(days=days_ago)
        session.execute(update(Page).where(Page.document_id == doc_id).values(sha256=sha, **keys))
        session.execute(
            update(InboundDocument).where(InboundDocument.id == doc_id).values(updated_at=when)
        )
        session.add(
            ReviewerEdit(
                document_id=doc_id,
                segment_no=1,
                field_path="patient.family_name",
                before="Quillfeather",
                after="Quillfeathers",
                editor="p1",
            )
        )
        session.add(
            FhirWrite(
                idempotency_key=uuid7(),
                document_id=doc_id,
                approved_by="p1",
                approved_at=when,
                request={"segments": [{"values": {"patient.family_name": "Quillfeathers"}}]},
                state="written",
                resource_ids={"ServiceRequest/1": "abc"},
                written_at=when,
            )
        )
        session.add(
            PatientConfirmation(
                id=uuid7(),
                document_id=doc_id,
                segment_no=1,
                phone_e164="+16175550142",
                message="Your clinic received a referral.",
                template_version="1",
                state="sent",
                requested_by="p1",
                requested_at=when,
                sent_at=when,
            )
        )
    return doc_id


def files_of(factory: Factory, doc_id: uuid.UUID) -> tuple[list[str], str]:
    with session_scope(factory) as session:
        page = session.execute(select(Page).where(Page.document_id == doc_id)).scalar_one()
        doc = session.get_one(InboundDocument, doc_id)
        return [str(k) for k in (page.image_key, page.thumb_key, page.ocr_key)], doc.storage_key


def sweep(factory: Factory, store: InMemoryObjectStore, policy: RetentionPolicy = POLICY) -> int:
    return RetentionSweep(factory, store, policy).run()


def database_text(factory: Factory) -> str:
    """Every row of every table as text, to look for values that should be gone."""
    with session_scope(factory) as session:
        tables = session.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        ).scalars()
        return "\n".join(
            str(row)
            for table in list(tables)
            for row in session.execute(text(f'SELECT t::text FROM "{table}" t')).scalars()  # noqa: S608
        )


def test_an_old_written_fax_keeps_only_its_record(session_factory: Factory) -> None:
    store = InMemoryObjectStore()
    doc_id = finished(session_factory, store)
    files, original = files_of(session_factory, doc_id)
    assert "Quillfeather" in database_text(session_factory)

    assert sweep(session_factory, store) == 1

    left = database_text(session_factory)
    for value in ("Quillfeather", "Aurelia", "XQZ123456789", "Palpitations", "6175550142"):
        assert value not in left
    assert not any(store.exists(key=key) for key in files)
    assert store.exists(key=original)  # the EHR record links to it
    with session_scope(session_factory) as session:
        for table in (Page, Extraction, PatientMatch, ReviewerEdit):
            assert session.execute(select(func.count()).select_from(table)).scalar_one() == 0
        write = session.execute(select(FhirWrite)).scalar_one()
        assert write.resource_ids == {"ServiceRequest/1": "abc"}
        assert original_object(session, doc_id)[0] == original
        detail = review_detail(session, doc_id)
        assert detail["purged_at"] is not None
        assert (detail["pages"], detail["segments"]) == ([], [])
        event = session.execute(
            select(AuditEvent).where(AuditEvent.action == "document.purged")
        ).scalar_one()
        assert event.detail == {"count": 3}
        assert verify_chain(session).ok

    assert sweep(session_factory, store) == 0  # nothing left to do, no second audit event


def test_only_finished_and_old_documents_are_touched(session_factory: Factory) -> None:
    store = InMemoryObjectStore()
    kept = [
        finished(session_factory, store, days_ago=29),
        finished(session_factory, store, state="READY_FOR_REVIEW", days_ago=400),
        finished(session_factory, store, state="WRITE_FAILED", days_ago=400),
        finished(session_factory, store, state="DEAD_LETTER", days_ago=400),
    ]
    waiting = finished(session_factory, store)  # its SMS is not sent yet
    with session_scope(session_factory) as session:
        session.execute(
            update(PatientConfirmation)
            .where(PatientConfirmation.document_id == waiting)
            .values(state="pending")
        )
    assert sweep(session_factory, store) == 0
    for doc_id in (*kept, waiting):
        files, original = files_of(session_factory, doc_id)
        assert all(store.exists(key=key) for key in (*files, original))


def test_a_rejected_fax_loses_its_original_too(session_factory: Factory) -> None:
    store = InMemoryObjectStore()
    doc_id = finished(session_factory, store, state="REJECTED")
    _, original = files_of(session_factory, doc_id)
    assert sweep(session_factory, store) == 1
    assert not store.exists(key=original)
    with session_scope(session_factory) as session, pytest.raises(ReviewError, match="not_found"):
        original_object(session, doc_id)


def test_the_original_of_a_written_fax_goes_when_the_clinic_says_so(
    session_factory: Factory,
) -> None:
    store = InMemoryObjectStore()
    doc_id = finished(session_factory, store, days_ago=100)
    _, original = files_of(session_factory, doc_id)
    assert sweep(session_factory, store, RetentionPolicy(30, 365)) == 1
    assert store.exists(key=original)
    assert sweep(session_factory, store, RetentionPolicy(30, 365)) == 0
    assert sweep(session_factory, store, RetentionPolicy(30, 90)) == 1
    assert not store.exists(key=original)


def test_a_page_shared_with_another_fax_stays(session_factory: Factory) -> None:
    store = InMemoryObjectStore()
    sha = "ab" * 32
    old = finished(session_factory, store, page_sha=sha)
    new = finished(session_factory, store, page_sha=sha, state="READY_FOR_REVIEW")
    files, _ = files_of(session_factory, old)
    assert sweep(session_factory, store) == 1
    assert all(store.exists(key=key) for key in files)
    with session_scope(session_factory) as session:
        session.execute(
            update(InboundDocument).where(InboundDocument.id == new).values(state="REJECTED")
        )
    assert sweep(session_factory, store) == 1
    assert not any(store.exists(key=key) for key in files)


def test_an_opt_out_outlives_the_fax(session_factory: Factory) -> None:
    store = InMemoryObjectStore()
    finished(session_factory, store)
    with session_scope(session_factory) as session:
        session.execute(update(PatientConfirmation).values(reply="opted_out", replied_at=NOW))
    assert sweep(session_factory, store) == 1
    with session_scope(session_factory) as session:
        row = session.execute(select(PatientConfirmation)).scalar_one()
        assert (row.phone_e164, row.message) == ("+16175550142", "")


class BrokenStore(InMemoryObjectStore):
    def __init__(self) -> None:
        super().__init__()
        self.broken = ""

    def delete(self, *, key: str) -> None:
        if key == self.broken:
            raise ConnectionError("storage down")
        super().delete(key=key)


def test_a_failed_purge_is_finished_by_the_next_sweep(session_factory: Factory) -> None:
    store = BrokenStore()
    bad = finished(session_factory, store, days_ago=50)
    finished(session_factory, store, days_ago=40)
    files, _ = files_of(session_factory, bad)
    store.broken = files[1]
    assert sweep(session_factory, store) == 1  # the other document is not held up
    with session_scope(session_factory) as session:
        assert session.get_one(InboundDocument, bad).purged_at is None
    store.broken = ""
    assert sweep(session_factory, store) == 1
    assert not any(store.exists(key=key) for key in files)


def test_a_sweep_waits_for_a_fax_that_is_being_prepared(session_factory: Factory) -> None:
    """Without the lock the sweep could delete a file the new fax just decided to reuse."""
    store = InMemoryObjectStore()
    sha = "cd" * 32
    old = finished(session_factory, store, page_sha=sha)
    new = finished(session_factory, store, state="READY_FOR_REVIEW")
    files, _ = files_of(session_factory, old)
    done = threading.Event()

    def purge() -> None:
        with session_scope(session_factory) as session:
            purge_document(session, store, old, POLICY, now=NOW)
        done.set()

    worker = threading.Thread(target=purge)
    with session_scope(session_factory) as preparing:
        lock_page_files(preparing, exclusive=False)
        worker.start()
        assert not done.wait(0.5)
        preparing.execute(update(Page).where(Page.document_id == new).values(sha256=sha))
    worker.join(timeout=10)
    assert done.is_set()
    assert all(store.exists(key=key) for key in files)
