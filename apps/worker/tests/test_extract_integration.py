"""Prepare, classify and extract end to end with fake OCR and a scripted model. Synthetic."""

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
from faxfhir_core.extraction_draft import ReferralDraft
from faxfhir_core.providers import LLMUsage, OCRPage, OCRWord, PageImage
from faxfhir_core.schemas import DocType as D
from faxfhir_core.second_read import IdentifierRead
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import Extraction, InboundDocument, Job
from faxfhir_platform.llm import LLMRefusalError
from faxfhir_platform.ocr import CachedOCR
from faxfhir_platform.queue import ClaimedJob
from faxfhir_platform.storage import InMemoryObjectStore
from faxfhir_worker.runner import Runner, RunResult
from faxfhir_worker.stages import build_handlers

from .pages import as_pdf, text_page

pytestmark = pytest.mark.integration

WORDS = ["Patient:", "TESTPATIENT,", "Alex", "NPI", "1234567893"]


class FakeOCR:
    name = "fake"
    version = "1"

    def recognize(self, *, page: int, png: bytes) -> OCRPage:
        words = [OCRWord(t, 0.9, (0.1 * i, 0.1, 0.1 * i + 0.08, 0.12)) for i, t in enumerate(WORDS)]
        return OCRPage(page, words, "fake", "1")


def field(value: str | None, page: int = 1) -> dict[str, Any]:
    return {
        "value": value,
        "confidence": 0.9,
        "page": page if value else None,
        "raw_text": value,
        "bbox": None,
    }


def referral_draft(given: str, page: int) -> ReferralDraft:
    e = field(None)
    return ReferralDraft.model_validate(
        {
            "patient": {
                "given_name": field(given, page),
                "family_name": field("TESTPATIENT", page),
                "birth_date": e,
                "sex": e,
                "phone": e,
                "address": {"line": e, "city": e, "state": e, "postal_code": e},
            },
            "coverage": {"payer_name": e, "member_id": e, "group_number": e},
            "referrer": {
                "name": e,
                "npi": field("1234567893", page),
                "practice": e,
                "phone": e,
                "fax": e,
            },
            "referral": {
                "specialty": e,
                "service": e,
                "reason_text": e,
                "reason_icd10": [],
                "priority": e,
            },
        }
    )


class ScriptedModel:
    name = "scripted"

    def __init__(self, kinds: Sequence[tuple[D, bool]]) -> None:
        self.kinds = kinds
        self.extract_calls: list[list[int]] = []
        self.second_read_text: str | None = None

    def extract(
        self,
        *,
        pages: Sequence[PageImage],
        output_schema: type[BaseModel],
        ocr_text: str,
        **_: Any,
    ) -> tuple[Any, LLMUsage]:
        usage = LLMUsage("scripted-1", 500, 50, 0.0012, 3)
        if output_schema is PacketClassification:
            labels = [
                PageLabel(page=i, doc_type=k, confidence=0.9, starts_new_document=new)
                for i, (k, new) in enumerate(self.kinds, start=1)
            ]
            return PacketClassification(pages=labels), usage
        if output_schema is IdentifierRead:
            self.second_read_text = ocr_text
            names = IdentifierRead.model_fields
            answer = {n: None for n in names} | {"referrer_npi": "1234567898"}
            return IdentifierRead.model_validate(answer), usage
        assert output_schema is ReferralDraft
        numbers = [p.page for p in pages]
        self.extract_calls.append(numbers)
        return referral_draft("Alex", numbers[0]), usage


def run_all(
    factory: sessionmaker[Session], kinds: Sequence[tuple[D, bool]], *, second_read: bool = False
) -> tuple[uuid.UUID, ScriptedModel]:
    store = InMemoryObjectStore()
    model = ScriptedModel(kinds)
    data = as_pdf(*[text_page(seed=i) for i in range(len(kinds))])
    doc_id = ingest_bytes(
        session_factory=factory, store=store, data=data, source="upload", actor="user:test"
    ).document_id
    handlers = build_handlers(
        store, ocr=CachedOCR(FakeOCR(), store), llm=model, second_read=second_read
    )
    runner = Runner(factory, handlers, worker_id="w")
    for _ in range(3):  # prepare, classify, extract
        assert runner.run_once() is RunResult.SUCCEEDED
    return doc_id, model


def test_each_referral_segment_is_extracted_with_evidence(
    session_factory: sessionmaker[Session],
) -> None:
    kinds = [
        (D.REFERRAL_FORM, True),
        (D.INSURANCE_CARD, True),
        (D.REFERRAL_FORM, True),
    ]
    doc_id, model = run_all(session_factory, kinds)
    assert model.extract_calls == [[1, 2], [3]]

    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert doc.state == "EXTRACTED"
        rows = list(
            session.execute(
                select(Extraction)
                .where(Extraction.document_id == doc_id)
                .order_by(Extraction.segment_no)
            ).scalars()
        )
        assert [r.segment_no for r in rows] == [1, 2]
        first = rows[0]
        assert (first.prompt_id, first.prompt_version, first.provider) == (
            "extract_referral",
            "v1",
            "scripted",
        )
        assert first.result["patient"]["family_name"]["evidence"]["page"] == 1
        assert first.result["attachments"] == [
            {"doc_type": "insurance_card", "first_page": 2, "last_page": 2}
        ]
        missing = {m["field_path"] for m in first.result["missing"]}
        assert missing == {"patient.birth_date", "coverage.member_id", "referral.reason_text"}
        assert first.checks["grounded"] == 3
        stages = set(session.execute(select(Job.stage).where(Job.document_id == doc_id)).scalars())
        assert "validate" in stages


def test_second_read_sees_no_ocr_text_and_is_stored(
    session_factory: sessionmaker[Session],
) -> None:
    doc_id, model = run_all(session_factory, [(D.REFERRAL_FORM, True)], second_read=True)
    assert model.second_read_text == ""  # nothing to copy from
    with session_scope(session_factory) as session:
        row = session.execute(
            select(Extraction).where(Extraction.document_id == doc_id)
        ).scalar_one()
        assert row.second_read == {
            "prompt": "verify_identifiers/v1",
            "fields": {
                "patient.given_name": {"verdict": "unread", "value": None},
                "patient.family_name": {"verdict": "unread", "value": None},
                "referrer.npi": {"verdict": "differs", "value": "1234567898"},
            },
        }
        assert row.result["referrer"]["npi"]["value"] == "1234567893"  # never replaced
        assert (row.input_tokens, row.latency_ms) == (1000, 6)  # both calls are counted


def test_a_refused_second_read_keeps_the_extraction(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = ScriptedModel.extract

    def refuse(self: ScriptedModel, **call: Any) -> tuple[Any, LLMUsage]:
        if call["output_schema"] is IdentifierRead:
            raise LLMRefusalError("model refused")
        return answer(self, **call)

    monkeypatch.setattr(ScriptedModel, "extract", refuse)
    doc_id, model = run_all(session_factory, [(D.REFERRAL_FORM, True)], second_read=True)
    assert model.extract_calls == [[1]]  # paid for once
    with session_scope(session_factory) as session:
        row = session.execute(
            select(Extraction).where(Extraction.document_id == doc_id)
        ).scalar_one()
        assert row.second_read is not None
        verdicts = {v["verdict"] for v in row.second_read["fields"].values()}
        assert verdicts == {"unread"}  # nothing was confirmed, and it says so


def test_second_read_is_off_by_default(session_factory: sessionmaker[Session]) -> None:
    doc_id, model = run_all(session_factory, [(D.REFERRAL_FORM, True)])
    assert model.second_read_text is None
    with session_scope(session_factory) as session:
        row = session.execute(
            select(Extraction).where(
                Extraction.document_id == doc_id, Extraction.second_read.is_(None)
            )
        ).scalar_one()  # SQL NULL, not a JSON null
        assert row.second_read is None


def test_rerun_of_extract_is_a_no_op(session_factory: sessionmaker[Session]) -> None:
    doc_id, _ = run_all(session_factory, [(D.REFERRAL_FORM, True)])
    store = InMemoryObjectStore()
    model = ScriptedModel([])
    handler = build_handlers(store, ocr=CachedOCR(FakeOCR(), store), llm=model)["extract"]
    with session_scope(session_factory) as session:
        job = session.execute(
            select(Job).where(Job.document_id == doc_id, Job.stage == "extract")
        ).scalar_one()
        claimed = ClaimedJob(
            id=job.id,
            document_id=doc_id,
            stage="extract",
            stage_version="1",
            attempt=2,
            max_attempts=5,
            worker_id="w2",
        )
        handler(session, claimed)  # document already EXTRACTED: nothing happens
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert doc.state == "EXTRACTED"
    assert model.extract_calls == []
