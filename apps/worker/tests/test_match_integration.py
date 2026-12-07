"""Match stage: candidate search, stored decision, audit, idempotency and failure handling."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.ingest import ingest_bytes
from faxfhir_core.schemas import DocType as D
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import AuditEvent, InboundDocument, Job, PatientMatch
from faxfhir_platform.ocr import CachedOCR
from faxfhir_platform.queue import ClaimedJob
from faxfhir_platform.storage import InMemoryObjectStore
from faxfhir_worker.runner import Runner, RunResult
from faxfhir_worker.stages import build_handlers

from .fhir_fakes import FakeFHIR, patient
from .pages import as_pdf, text_page
from .test_extract_integration import FakeOCR, ScriptedModel

pytestmark = pytest.mark.integration

# The scripted extraction reads "Alex TESTPATIENT" without a birth date.


def run_to_match(
    factory: sessionmaker[Session], fhir: FakeFHIR, kinds: list[tuple[D, bool]] | None = None
) -> tuple[uuid.UUID, Runner]:
    kinds = kinds or [(D.REFERRAL_FORM, True)]
    store = InMemoryObjectStore()
    doc_id = ingest_bytes(
        session_factory=factory,
        store=store,
        data=as_pdf(*[text_page(seed=i) for i in range(len(kinds))]),
        source="upload",
        actor="user:t",
    ).document_id
    runner = Runner(
        factory,
        build_handlers(store, ocr=CachedOCR(FakeOCR(), store), llm=ScriptedModel(kinds), fhir=fhir),
        worker_id="w",
    )
    for _ in range(4):  # prepare, classify, extract, validate
        assert runner.run_once() is RunResult.SUCCEEDED
    return doc_id, runner


def matches(factory: sessionmaker[Session], doc_id: uuid.UUID) -> list[PatientMatch]:
    with session_scope(factory) as session:
        rows = session.execute(
            select(PatientMatch)
            .where(PatientMatch.document_id == doc_id)
            .order_by(PatientMatch.segment_no)
        ).scalars()
        result = list(rows)
        session.expunge_all()
        return result


def jobs(factory: sessionmaker[Session], doc_id: uuid.UUID) -> dict[str, str]:
    with session_scope(factory) as session:
        rows = session.execute(select(Job).where(Job.document_id == doc_id)).scalars()
        return {j.stage: j.state for j in rows}


def test_clear_candidate_is_recorded_and_route_is_enqueued(
    session_factory: sessionmaker[Session],
) -> None:
    fhir = FakeFHIR([patient("p-1", "Alex", "Testpatient"), patient("p-2", "Maria", "Okafor")])
    doc_id, runner = run_to_match(session_factory, fhir)
    assert runner.run_once() is RunResult.SUCCEEDED

    assert fhir.queries
    assert all(q["_revinclude"] == "Coverage:beneficiary" for q in fhir.queries)
    assert {k: v for k, v in fhir.queries[0].items() if not k.startswith("_")} == {
        "family": "TES",
        "given": "A",
    }
    (row,) = matches(session_factory, doc_id)
    assert row.matcher_version == "1"
    assert row.fhir_server == "fake"
    assert row.best_fhir_id == "p-1"
    assert row.candidate_count == 2
    assert [c["fhir_id"] for c in row.candidates] == ["p-1", "p-2"]
    assert set(row.candidates[0]) == {"fhir_id", "score", "features"}
    assert not row.search_truncated
    # Without a birth date the name alone never reaches "existing".
    assert row.decision in ("possible_duplicate", "new")

    assert jobs(session_factory, doc_id)["route"] == "queued"
    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert doc.state == "VALIDATED"
        events = session.execute(
            select(AuditEvent).where(AuditEvent.action == "patient_match.decided")
        ).scalars()
        details = [e.detail for e in events if e.object_ref == f"document:{doc_id}"]
        assert details == [
            {"stage": "match", "stage_version": "1", "reason_code": row.decision, "count": 2}
        ]


def test_no_candidates_means_new_and_route_reads_it(
    session_factory: sessionmaker[Session],
) -> None:
    doc_id, runner = run_to_match(session_factory, FakeFHIR())
    assert runner.run_once() is RunResult.SUCCEEDED  # match
    (row,) = matches(session_factory, doc_id)
    assert (row.decision, row.best_fhir_id, row.candidates) == ("new", None, [])

    assert runner.run_once() is RunResult.SUCCEEDED  # route
    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert doc.routing is not None
        assert not any(r.startswith("patient_match:") for r in doc.routing["reasons"])


def test_each_packet_segment_is_matched(session_factory: sessionmaker[Session]) -> None:
    kinds = [(D.REFERRAL_FORM, True), (D.REFERRAL_FORM, True)]
    doc_id, runner = run_to_match(session_factory, FakeFHIR(), kinds)
    assert runner.run_once() is RunResult.SUCCEEDED
    assert [m.segment_no for m in matches(session_factory, doc_id)] == [1, 2]


def test_rerun_is_idempotent(session_factory: sessionmaker[Session]) -> None:
    fhir = FakeFHIR([patient("p-1", "Alex", "Testpatient")])
    doc_id, runner = run_to_match(session_factory, fhir)
    assert runner.run_once() is RunResult.SUCCEEDED
    searched = len(fhir.queries)

    redelivered = ClaimedJob(  # the same job again, as after a crash before commit
        id=uuid.uuid4(),
        document_id=doc_id,
        stage="match",
        stage_version="1",
        attempt=2,
        max_attempts=5,
        worker_id="w",
    )
    handler: Any = runner.handlers["match"]
    with session_scope(session_factory) as session:
        handler(session, redelivered)
    assert len(fhir.queries) == searched  # no second search
    assert len(matches(session_factory, doc_id)) == 1


def test_unreachable_fhir_server_fails_the_job_instead_of_guessing_new(
    session_factory: sessionmaker[Session],
) -> None:
    doc_id, runner = run_to_match(session_factory, FakeFHIR(fail=True))
    assert runner.run_once() is RunResult.RETRY_SCHEDULED
    assert matches(session_factory, doc_id) == []
    assert "route" not in jobs(session_factory, doc_id)
