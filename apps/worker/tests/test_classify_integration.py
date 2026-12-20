"""Classify stage end to end with a fake OCR engine and a scripted model."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

import pytest
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.ingest import ingest_bytes
from faxfhir_core.classification import PacketClassification, PageLabel
from faxfhir_core.providers import LLMUsage, OCRPage, OCRWord, PageImage
from faxfhir_core.schemas import DocType as D
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import InboundDocument, Job, Page
from faxfhir_platform.ocr import CachedOCR
from faxfhir_platform.storage import InMemoryObjectStore
from faxfhir_worker.runner import Runner, RunResult
from faxfhir_worker.stages import build_handlers

from .pages import as_pdf, text_page

pytestmark = pytest.mark.integration


class FakeOCR:
    name = "fake"
    version = "1"

    def __init__(self) -> None:
        self.calls = 0

    def recognize(self, *, page: int, png: bytes) -> OCRPage:
        self.calls += 1
        return OCRPage(page, [OCRWord("SYNTHETIC", 0.9, (0.1, 0.1, 0.2, 0.12))], "fake", "1")


class ScriptedModel:
    name = "scripted"

    def __init__(self, kinds: Sequence[tuple[D, bool]]) -> None:
        self.kinds = kinds
        self.seen_pages = 0

    def extract(
        self, *, pages: Sequence[PageImage], output_schema: type[BaseModel], **_: Any
    ) -> tuple[Any, LLMUsage]:
        assert output_schema is PacketClassification
        self.seen_pages = len(pages)
        result = PacketClassification(
            pages=[
                PageLabel(page=i, doc_type=k, confidence=0.88, starts_new_document=new)
                for i, (k, new) in enumerate(self.kinds, start=1)
            ]
        )
        return result, LLMUsage("scripted", 100, 10, 0.0, 1)


def run_pipeline(
    factory: sessionmaker[Session], kinds: Sequence[tuple[D, bool]], pages: int
) -> tuple[uuid.UUID, InMemoryObjectStore, FakeOCR]:
    store = InMemoryObjectStore()
    ocr = FakeOCR()
    data = as_pdf(*[text_page(seed=i) for i in range(pages)])
    doc_id = ingest_bytes(
        session_factory=factory, store=store, data=data, source="upload", actor="user:test"
    ).document_id
    runner = Runner(
        factory,
        build_handlers(store, ocr=CachedOCR(ocr, store), llm=ScriptedModel(kinds)),
        worker_id="w",
    )
    assert runner.run_once() is RunResult.SUCCEEDED  # prepare
    assert runner.run_once() is RunResult.SUCCEEDED  # classify
    return doc_id, store, ocr


def test_two_referral_packet_is_classified_and_extract_enqueued(
    session_factory: sessionmaker[Session],
) -> None:
    kinds = [(D.COVER_SHEET, True), (D.REFERRAL_FORM, True), (D.REFERRAL_FORM, True)]
    doc_id, store, ocr = run_pipeline(session_factory, kinds, pages=3)

    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert doc.state == "CLASSIFIED"
        pages = list(
            session.execute(
                select(Page).where(Page.document_id == doc_id).order_by(Page.page_no)
            ).scalars()
        )
        assert [(p.doc_type, p.segment_no) for p in pages] == [
            ("cover_sheet", None),
            ("referral_form", 1),
            ("referral_form", 2),
        ]
        assert all(p.ocr_key and store.exists(key=p.ocr_key) for p in pages)
        assert all(p.doc_type_confidence == 0.88 for p in pages)
        stages = set(session.execute(select(Job.stage).where(Job.document_id == doc_id)).scalars())
        assert "extract" in stages
    assert ocr.calls == 3


def test_illegible_referral_page_is_flagged_and_still_extracted(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    noise = [OCRWord(t, 0.2, (0.1, 0.1, 0.2, 0.12)) for t in ("ry", "oo.", "au")]
    monkeypatch.setattr(
        FakeOCR, "recognize", lambda self, *, page, png: OCRPage(page, noise, "fake", "1")
    )
    kinds = [(D.REFERRAL_FORM, True), (D.INSURANCE_CARD, False)]
    doc_id, _, _ = run_pipeline(session_factory, kinds, pages=2)
    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert doc.state == "CLASSIFIED"
        flags = session.execute(
            select(Page.needs_refax).where(Page.document_id == doc_id).order_by(Page.page_no)
        ).scalars()
        assert list(flags) == [True, False]  # a card has little text by nature


def test_packet_without_referral_needs_attention(session_factory: sessionmaker[Session]) -> None:
    doc_id, _, _ = run_pipeline(session_factory, [(D.REFILL_REQUEST, True)], pages=1)
    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert (doc.state, doc.attention_reason) == ("NEEDS_ATTENTION", "no_referral")


def test_wrong_label_count_fails_the_job(session_factory: sessionmaker[Session]) -> None:
    store = InMemoryObjectStore()
    data = as_pdf(text_page(seed=1), text_page(seed=2))
    doc_id = ingest_bytes(
        session_factory=session_factory, store=store, data=data, source="upload", actor="user:t"
    ).document_id
    model = ScriptedModel([(D.REFERRAL_FORM, True)])  # one label for two pages
    runner = Runner(
        session_factory,
        build_handlers(store, ocr=CachedOCR(FakeOCR(), store), llm=model),
        worker_id="w",
    )
    assert runner.run_once() is RunResult.SUCCEEDED
    assert runner.run_once() is RunResult.RETRY_SCHEDULED
    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert doc.state == "PREPARED"


NOTICE = [
    "PRIOR AUTHORIZATION DETERMINATION",
    "Date of notice: 12/01/2026",
    "Member: Quillfeather, Aurelia Member ID: XQZ123456789",
    "Requesting provider: Dr. Synthetic Example NPI: 1234567893",
    "Service: Cardiology consult Reference #: PA123456789",
    "Decision: APPROVED",
]


class NoticeOCR(FakeOCR):
    """Reads every page as the same synthetic determination notice."""

    def recognize(self, *, page: int, png: bytes) -> OCRPage:
        self.calls += 1
        words = []
        for row, line in enumerate(NOTICE):
            x, y = 0.05, 0.05 + row * 0.04
            for token in line.split():
                words.append(OCRWord(token, 0.95, (x, y, x + 0.01 * len(token), y + 0.02)))
                x += 0.01 * len(token) + 0.01
        return OCRPage(page, words, "fake", "1")


def run_with(
    factory: sessionmaker[Session], kinds: Sequence[tuple[D, bool]], ocr: FakeOCR
) -> uuid.UUID:
    store = InMemoryObjectStore()
    data = as_pdf(*[text_page(seed=i) for i in range(len(kinds))])
    doc_id = ingest_bytes(
        session_factory=factory, store=store, data=data, source="upload", actor="user:test"
    ).document_id
    runner = Runner(
        factory,
        build_handlers(store, ocr=CachedOCR(ocr, store), llm=ScriptedModel(kinds)),
        worker_id="w",
    )
    assert runner.run_once() is RunResult.SUCCEEDED  # prepare
    assert runner.run_once() is RunResult.SUCCEEDED  # classify
    return doc_id


def test_determination_segment_is_parsed_and_stored(
    session_factory: sessionmaker[Session],
) -> None:
    from faxfhir_platform.db.models import PriorAuthDetermination

    kinds = [(D.REFERRAL_FORM, True), (D.PRIOR_AUTH_DECISION, True)]
    doc_id = run_with(session_factory, kinds, NoticeOCR())
    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert doc.state == "CLASSIFIED"
        (row,) = session.execute(
            select(PriorAuthDetermination).where(PriorAuthDetermination.document_id == doc_id)
        ).scalars()
        assert (row.segment_no, row.outcome, row.parser_version) == (2, "approved", "1")
        assert row.result["member_id"]["value"] == "XQZ123456789"
        assert row.result["reference_number"]["evidence"]["page"] == 2
        assert row.linked_document_id is None


def test_packet_of_determinations_needs_attention_with_its_own_reason(
    session_factory: sessionmaker[Session],
) -> None:
    doc_id = run_with(session_factory, [(D.PRIOR_AUTH_DECISION, True)], NoticeOCR())
    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert (doc.state, doc.attention_reason) == ("NEEDS_ATTENTION", "prior_auth_decision")
