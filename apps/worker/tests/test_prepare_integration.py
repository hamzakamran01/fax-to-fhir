"""Prepare stage end to end: ingest a file, run the worker, inspect pages and routing."""

from __future__ import annotations

import uuid

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.ingest import ingest_bytes
from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import InboundDocument, Job, Page
from faxfhir_platform.queue import ClaimedJob
from faxfhir_platform.storage import InMemoryObjectStore
from faxfhir_worker.runner import Runner, RunResult
from faxfhir_worker.stages import build_handlers

from .pages import as_pdf, as_tiff, blurred, text_page

pytestmark = pytest.mark.integration


def ingest_and_run(
    factory: sessionmaker[Session], store: InMemoryObjectStore, data: bytes
) -> uuid.UUID:
    result = ingest_bytes(
        session_factory=factory, store=store, data=data, source="upload", actor="user:test"
    )
    runner = Runner(factory, build_handlers(store), worker_id="w")
    assert runner.run_once() is RunResult.SUCCEEDED
    return result.document_id


def load(factory: sessionmaker[Session], doc_id: uuid.UUID) -> tuple[InboundDocument, list[Page]]:
    with session_scope(factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        pages = list(
            session.execute(
                select(Page).where(Page.document_id == doc_id).order_by(Page.page_no)
            ).scalars()
        )
        return doc, pages


def test_clean_pdf_is_prepared_and_classify_is_enqueued(
    session_factory: sessionmaker[Session],
) -> None:
    store = InMemoryObjectStore()
    skewed = text_page(seed=3).rotate(1.5, expand=True, fillcolor=255)
    doc_id = ingest_and_run(session_factory, store, as_pdf(text_page(), skewed))

    doc, pages = load(session_factory, doc_id)
    assert (doc.state, doc.page_count) == ("PREPARED", 2)
    assert [p.page_no for p in pages] == [1, 2]
    assert all(store.exists(key=p.image_key) for p in pages)
    assert all(p.thumb_key and store.exists(key=p.thumb_key) for p in pages)
    assert all(p.quality_score is not None and p.quality_score > 0.5 for p in pages)
    assert pages[1].skew_degrees == pytest.approx(-1.5, abs=0.35)

    with session_scope(session_factory) as session:
        stages = {stage: state for stage, state in session.execute(select(Job.stage, Job.state))}
        assert stages == {"prepare": "succeeded", "classify": "queued"}
        assert verify_chain(session).ok


def test_one_blurry_page_is_flagged_and_the_fax_goes_on(
    session_factory: sessionmaker[Session],
) -> None:
    store = InMemoryObjectStore()
    doc_id = ingest_and_run(
        session_factory, store, as_tiff(text_page(), blurred(text_page(seed=4)))
    )
    doc, pages = load(session_factory, doc_id)
    assert doc.state == "PREPARED"
    assert [p.needs_refax for p in pages] == [False, True]  # routing asks a person to look


def test_a_fax_nobody_can_read_stops(session_factory: sessionmaker[Session]) -> None:
    store = InMemoryObjectStore()
    blank = Image.new("L", (1700, 2200), 255)
    doc_id = ingest_and_run(session_factory, store, as_tiff(blurred(text_page()), blank))
    doc, pages = load(session_factory, doc_id)
    assert (doc.state, doc.attention_reason) == ("NEEDS_ATTENTION", "needs_refax")
    assert [p.needs_refax for p in pages] == [True, False]
    with session_scope(session_factory) as session:
        assert "classify" not in set(session.execute(select(Job.stage)).scalars())


def test_unreadable_pdf_routes_to_needs_attention(session_factory: sessionmaker[Session]) -> None:
    store = InMemoryObjectStore()
    doc_id = ingest_and_run(session_factory, store, b"%PDF-1.7 this is not really a pdf")
    doc, pages = load(session_factory, doc_id)
    assert (doc.state, doc.attention_reason, pages) == ("NEEDS_ATTENTION", "unreadable", [])


def test_rerun_after_success_changes_nothing(session_factory: sessionmaker[Session]) -> None:
    store = InMemoryObjectStore()
    doc_id = ingest_and_run(session_factory, store, as_pdf(text_page()))
    puts = store.put_count
    handler = build_handlers(store)["prepare"]
    with session_scope(session_factory) as session:
        job = session.execute(select(Job).where(Job.stage == "prepare")).scalar_one()
        handler(
            session,
            ClaimedJob(
                id=job.id,
                document_id=doc_id,
                stage="prepare",
                stage_version="1",
                attempt=2,
                max_attempts=5,
                worker_id="w",
            ),
        )
    doc, pages = load(session_factory, doc_id)
    assert (doc.state, len(pages), store.put_count) == ("PREPARED", 1, puts)
