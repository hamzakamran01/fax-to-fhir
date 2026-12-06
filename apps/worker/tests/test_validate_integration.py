"""Prepare through validate end to end (fake OCR, scripted model). Synthetic data."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.ingest import ingest_bytes
from faxfhir_core.schemas import DocType as D
from faxfhir_core.validation import inputs_from_json
from faxfhir_core.validators.base import Check, Status
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import Extraction, InboundDocument, Job
from faxfhir_platform.ocr import CachedOCR
from faxfhir_platform.storage import InMemoryObjectStore
from faxfhir_worker.runner import Runner, RunResult
from faxfhir_worker.stages import build_handlers

from .pages import as_pdf, text_page
from .test_extract_integration import FakeOCR, ScriptedModel

pytestmark = pytest.mark.integration


def test_validation_is_stored_and_match_enqueued(session_factory: sessionmaker[Session]) -> None:
    store = InMemoryObjectStore()
    registry_calls: list[str] = []

    def registry(npi: str, name: str | None) -> Check:
        registry_calls.append(npi)
        return Check(Status.OK, "ok", npi)

    data = as_pdf(text_page(seed=1))
    doc_id = ingest_bytes(
        session_factory=session_factory, store=store, data=data, source="upload", actor="user:t"
    ).document_id
    runner = Runner(
        session_factory,
        build_handlers(
            store,
            ocr=CachedOCR(FakeOCR(), store),
            llm=ScriptedModel([(D.REFERRAL_FORM, True)]),
            icd10_codes=frozenset({"M1711"}),
            npi_registry=registry,
        ),
        worker_id="w",
    )
    for _ in range(4):  # prepare, classify, extract, validate
        assert runner.run_once() is RunResult.SUCCEEDED

    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert doc.state == "VALIDATED"
        row = session.execute(
            select(Extraction).where(Extraction.document_id == doc_id)
        ).scalar_one()
        assert row.validation is not None
        fields = {f.field_path: f for f in inputs_from_json(row.validation)}
        assert fields["referrer.npi"].check is not None
        assert fields["referrer.npi"].check.status is Status.OK
        assert fields["patient.birth_date"].has_value is False
        stages = set(session.execute(select(Job.stage).where(Job.document_id == doc_id)).scalars())
        assert "match" in stages
    assert registry_calls == ["1234567893"]
