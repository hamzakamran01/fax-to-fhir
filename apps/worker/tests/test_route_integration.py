"""Route stage: validated documents move to review or attention with stored reasons."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.ingest import ingest_bytes
from faxfhir_core.schemas import DocType as D
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import InboundDocument
from faxfhir_platform.ocr import CachedOCR
from faxfhir_platform.queue import enqueue
from faxfhir_platform.storage import InMemoryObjectStore
from faxfhir_worker.runner import Runner, RunResult
from faxfhir_worker.stages import build_handlers

from .pages import as_pdf, text_page
from .test_extract_integration import FakeOCR, ScriptedModel

pytestmark = pytest.mark.integration


def validated_document(factory: sessionmaker[Session]) -> tuple[uuid.UUID, Runner]:
    store = InMemoryObjectStore()
    doc_id = ingest_bytes(
        session_factory=factory,
        store=store,
        data=as_pdf(text_page(seed=4)),
        source="upload",
        actor="user:t",
    ).document_id
    runner = Runner(
        factory,
        build_handlers(
            store, ocr=CachedOCR(FakeOCR(), store), llm=ScriptedModel([(D.REFERRAL_FORM, True)])
        ),
        worker_id="w",
    )
    for _ in range(4):  # prepare, classify, extract, validate
        assert runner.run_once() is RunResult.SUCCEEDED
    return doc_id, runner


def test_document_with_missing_critical_fields_needs_attention(
    session_factory: sessionmaker[Session],
) -> None:
    doc_id, runner = validated_document(session_factory)
    with session_scope(session_factory) as session:
        enqueue(session, document_id=doc_id, stage="route", stage_version="1")
    assert runner.run_once() is RunResult.SUCCEEDED

    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert doc.state == "NEEDS_ATTENTION"
        assert doc.attention_reason == "patient.birth_date:missing"
        assert doc.priority == "routine"
        assert doc.sla_due_at is not None
        assert doc.sla_due_at > doc.received_at
        routing = doc.routing
        assert routing is not None
        assert routing["target"] == "NEEDS_ATTENTION"
        assert "s1:coverage.member_id:missing" in routing["reasons"]
        assert routing["thresholds_version"]
        flagged = {f["path"] for f in routing["segments"][0]["fields"] if f["highlight"]}
        assert "patient.birth_date" in flagged
        assert "value" not in str(routing)  # decisions carry paths and codes, never values
