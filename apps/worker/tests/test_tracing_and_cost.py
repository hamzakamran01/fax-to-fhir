"""Tracing with PHI masked, per-stage latency and cost per referral (PRD F12, PLAN.md 3.8).

The canary test pushes synthetic patient values through every path that makes
spans (API requests with values in the path, query and body, a stage failing with
a value in its exception message, a FHIR search with values as parameters, an
approval written to FHIR) and checks that none of them leaves in an exported span.
The raw spans must contain a canary, which shows the test can see a leak.
"""

from __future__ import annotations

import json
import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import StageRun
from faxfhir_platform.fhir import MedplumClient, MedplumSettings
from faxfhir_platform.queue import ClaimedJob, enqueue
from faxfhir_platform.telemetry import record_model_usage, record_ocr_page
from faxfhir_platform.testing.fixtures import SpanRecorder
from faxfhir_worker.relay import RelayResult
from faxfhir_worker.runner import Runner, RunResult

from .review_seed import seed

pytestmark = pytest.mark.integration

CANARIES = ("Quillfeather", "Aurelia", "XQZ123456789", "1961-04-02")


def _dump(spans: Any) -> str:
    return "\n".join(span.to_json() for span in spans)


def _approve(env: dict[str, Any], doc_id: uuid.UUID, version: int) -> None:
    response = env["http"].post(
        f"/v1/documents/{doc_id}/approve",
        json={"state_version": version, "patients": []},
        headers={**env["token"]("rev"), "Idempotency-Key": str(uuid.uuid4())},
    )
    assert response.status_code == 200, response.text


def _version(env: dict[str, Any], doc_id: uuid.UUID) -> int:
    detail = env["http"].get(f"/v1/documents/{doc_id}", headers=env["token"]("rev")).json()
    return int(detail["state_version"])


def _enqueue(factory: sessionmaker[Session], doc_id: uuid.UUID, stage: str) -> None:
    with session_scope(factory) as session:
        enqueue(session, document_id=doc_id, stage=stage, stage_version="1", max_attempts=3)


def test_no_phi_leaves_in_any_span(
    env: dict[str, Any], session_factory: sessionmaker[Session], spans: SpanRecorder
) -> None:
    http, rev = env["http"], env["token"]("rev")
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])

    # API: values in the query, in an unmatched path and in a request body.
    assert http.get("/v1/queue", params={"q": "Quillfeather", "dob": "1961-04-02"}, headers=rev)
    http.get("/v1/documents/Quillfeather-Aurelia", headers=rev)
    assert http.get(f"/v1/documents/{doc_id}", headers=rev).status_code == 200
    edit = http.put(
        f"/v1/documents/{doc_id}/segments/1/fields/patient.family_name",
        json={"value": "Quillfeather-Smith"},
        headers=rev,
    )
    assert edit.status_code == 200, edit.text

    # A stage that fails with values in its exception message.
    def failing(session: Session, job: ClaimedJob) -> None:
        raise ValueError("could not parse Quillfeather born 1961-04-02, member XQZ123456789")

    _enqueue(session_factory, doc_id, "extract")
    runner = Runner(session_factory=session_factory, handlers={"extract": failing}, worker_id="w")
    assert runner.run_once() is RunResult.RETRY_SCHEDULED

    # A FHIR search with values as parameters.
    def medplum(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/oauth2/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        return httpx.Response(200, json={"resourceType": "Bundle", "entry": []})

    client = MedplumClient(
        MedplumSettings("http://medplum.test/", "c", "s"), transport=httpx.MockTransport(medplum)
    )
    client.search("Patient", {"family": "Quillfeather", "birthdate": "1961-04-02"})
    client.close()

    # An approval written to FHIR.
    _approve(env, doc_id, _version(env, doc_id))
    assert env["relay"].run_once() is RelayResult.WRITTEN

    raw, masked = _dump(spans.raw.get_finished_spans()), _dump(spans.masked.get_finished_spans())
    assert any(canary in raw for canary in CANARIES), "the test did not exercise a leak path"
    for canary in CANARIES:
        assert canary not in masked, canary
    names = {span.name for span in spans.masked.get_finished_spans()}
    assert {"stage", "fhir.search", "fhir.write", "GET /v1/documents/{document_id}"} <= names
    stage = next(s for s in spans.masked.get_finished_spans() if s.name == "stage")
    assert stage.attributes is not None
    assert stage.attributes["faxfhir.outcome"] == "retry_scheduled"
    assert stage.attributes["error.type"] == "ValueError"
    with session_scope(session_factory) as session:
        run = session.execute(select(StageRun)).scalar_one()
        assert (run.outcome, run.error_class, run.attempt) == ("retry_scheduled", "ValueError", 1)


def test_stage_latency_and_cost_per_referral(
    env: dict[str, Any], session_factory: sessionmaker[Session], spans: SpanRecorder
) -> None:
    def classify(session: Session, job: ClaimedJob) -> None:
        for _ in range(2):
            record_ocr_page(cost_usd=0.0015)
        record_model_usage(input_tokens=1000, output_tokens=100, cost_usd=0.002)

    def extract(session: Session, job: ClaimedJob) -> None:
        record_model_usage(input_tokens=3000, output_tokens=500, cost_usd=0.008)

    runner = Runner(
        session_factory=session_factory,
        handlers={"classify": classify, "extract": extract},
        worker_id="w",
    )
    docs = []
    for _ in range(2):
        with session_scope(session_factory) as session:
            doc_id = seed(session, env["store"])
        docs.append(doc_id)
        _enqueue(session_factory, doc_id, "classify")
        _enqueue(session_factory, doc_id, "extract")
    while runner.run_once() is not RunResult.IDLE:
        pass
    _approve(env, docs[0], _version(env, docs[0]))
    assert env["relay"].run_once() is RelayResult.WRITTEN

    with session_scope(session_factory) as session:
        runs = session.execute(select(StageRun).order_by(StageRun.started_at)).scalars().all()
        assert len(runs) == 4
        assert {r.outcome for r in runs} == {"succeeded"}
        classify_run = next(r for r in runs if r.stage == "classify")
        assert (classify_run.ocr_pages, classify_run.ocr_cost_usd) == (2, Decimal("0.003000"))
        assert (classify_run.input_tokens, classify_run.model_cost_usd) == (
            1000,
            Decimal("0.002000"),
        )

    sup = env["token"]("sup")
    assert env["http"].get("/v1/metrics/pipeline", headers=env["token"]("rev")).status_code == 403
    assert env["http"].get("/v1/metrics/pipeline").status_code == 401
    assert env["http"].get("/v1/metrics/pipeline?days=0", headers=sup).status_code == 422
    body = env["http"].get("/v1/metrics/pipeline?days=7", headers=sup).json()
    stages = {s["stage"]: s for s in body["stages"]}
    assert set(stages) == {"classify", "extract"}
    assert stages["classify"]["runs"] == 2
    assert stages["classify"]["failed_runs"] == 0
    assert stages["extract"]["p95_ms"] >= stages["extract"]["p50_ms"] >= 0
    # Per referral: 2 OCR pages (0.003) + classify (0.002) + extract (0.008).
    assert body["cost"] == {
        "documents": 2,
        "total_usd": "0.026000",
        "per_document_mean_usd": "0.013000",
        "per_document_p50_usd": "0.013000",
        "per_document_p95_usd": "0.013000",
        "model_tokens": 9200,
        "ocr_pages": 4,
    }
    assert body["writes"]["written"] == 1
    assert body["writes"]["approval_to_written_p95_ms"] >= 0
    assert "Quillfeather" not in json.dumps(body)
