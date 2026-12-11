"""Missing-information outreach, end to end without a FHIR server (integration).

API (draft, approve, mark sent) plus the worker's outreach relay, against the
conditional-create fake. Synthetic values only.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import AuditEvent, Extraction, InboundDocument, OutreachRequest
from faxfhir_platform.fhir import FHIRError, FHIRUnavailableError
from faxfhir_platform.flags import WRITES_PAUSED, set_flag
from faxfhir_worker.outreach_relay import OutreachRelay
from faxfhir_worker.relay import RelayResult

from .fhir_fakes import ConditionalFHIR
from .review_seed import result_json, seed

pytestmark = pytest.mark.integration


@pytest.fixture
def relay(env: dict[str, Any], session_factory: sessionmaker[Session]) -> OutreachRelay:
    return OutreachRelay(
        session_factory=session_factory, fhir=env["fhir"], store=env["store"], worker_id="o1"
    )


def draft(env: dict[str, Any], doc_id: uuid.UUID, who: str = "rev") -> dict[str, Any]:
    response = env["http"].get(f"/v1/documents/{doc_id}/outreach", headers=env["token"](who))
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def request(
    env: dict[str, Any],
    doc_id: uuid.UUID,
    key: str,
    *,
    items: list[str],
    letter: str = "Please send the missing items.",
    segment_no: int = 1,
    who: str = "rev",
) -> Any:
    return env["http"].post(
        f"/v1/documents/{doc_id}/outreach",
        json={"segment_no": segment_no, "items": items, "letter": letter},
        headers={**env["token"](who), "Idempotency-Key": key},
    )


def due_now(factory: sessionmaker[Session]) -> None:
    with session_scope(factory) as session:
        for row in session.execute(select(OutreachRequest)).scalars():
            row.next_attempt_at = func.now() - dt.timedelta(seconds=1)  # type: ignore[assignment]


def test_draft_request_write_and_mark_sent(
    env: dict[str, Any], session_factory: sessionmaker[Session], relay: OutreachRelay
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"], result=result_json(coverage={}))

    body = draft(env, doc_id)
    (segment,) = body["segments"]
    assert [i["item"] for i in segment["items"]] == ["insurance", "clinical_notes"]
    assert body["reference"] in segment["letter"]
    assert "Aurelia Quillfeather, date of birth 1961-04-02" in segment["letter"]
    assert {i["item"] for i in body["all_items"]} >= {"insurance", "referrer_npi"}
    assert body["requests"] == []

    key = body["request_id"]
    chosen = (
        env["http"]
        .get(
            f"/v1/documents/{doc_id}/outreach/letter",
            params={"segment_no": 1, "items": "referrer_npi,insurance", "request_id": key},
            headers=env["token"]("rev"),
        )
        .json()["letter"]
    )
    assert "1. Insurance details" in chosen
    assert "2. Referring provider's NPI" in chosen
    assert "clinical notes" not in chosen
    assert body["reference"] in chosen
    bad = env["http"].get(
        f"/v1/documents/{doc_id}/outreach/letter",
        params={"segment_no": 1, "items": "nope", "request_id": key},
        headers=env["token"]("rev"),
    )
    assert bad.status_code == 422
    first = request(env, doc_id, key, items=["insurance"], letter=segment["letter"])
    assert first.json() == {"request_id": key, "replayed": False}
    assert request(env, doc_id, key, items=["insurance"]).json()["replayed"] is True

    assert relay.run_once() is RelayResult.WRITTEN
    assert relay.run_once() is RelayResult.IDLE
    fhir: ConditionalFHIR = env["fhir"]
    assert fhir.count("CommunicationRequest") == 1
    assert fhir.count("DocumentReference") == 1
    assert fhir.count("Practitioner") == 1
    assert fhir.count("Provenance") == 1

    after = draft(env, doc_id)
    (made,) = after["requests"]
    assert made["request_id"] == key
    assert made["items"] == ["insurance"]
    assert made["write_state"] == "written"
    assert made["communication_request"].startswith("CommunicationRequest/")
    assert made["letter"] == segment["letter"]
    assert made["sent_at"] is None
    assert after["request_id"] != key  # every draft gets a fresh id

    sent = env["http"].post(f"/v1/outreach/{key}/sent", headers=env["token"]("rev"))
    assert sent.json() == {"request_id": key, "changed": True}
    again = env["http"].post(f"/v1/outreach/{key}/sent", headers=env["token"]("rev"))
    assert again.json()["changed"] is False
    assert draft(env, doc_id)["requests"][0]["sent_by"] == "rev"

    with session_scope(session_factory) as session:
        actions = set(session.execute(select(AuditEvent.action)).scalars())
        assert {"outreach.requested", "outreach.written", "outreach.sent"} <= actions
        assert verify_chain(session).ok
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert doc.state == "READY_FOR_REVIEW"  # outreach never decides the referral


def test_referral_write_after_outreach_reuses_the_document_reference(
    env: dict[str, Any], session_factory: sessionmaker[Session], relay: OutreachRelay
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
    body = draft(env, doc_id)
    request(env, doc_id, body["request_id"], items=["clinical_notes"])
    assert relay.run_once() is RelayResult.WRITTEN
    with session_scope(session_factory) as session:
        v = session.get(InboundDocument, doc_id)
        assert v is not None
        version = v.state_version
    approved = env["http"].post(
        f"/v1/documents/{doc_id}/approve",
        json={"state_version": version, "patients": []},
        headers={**env["token"]("rev"), "Idempotency-Key": str(uuid.uuid4())},
    )
    assert approved.status_code == 200
    assert env["relay"].run_once() is RelayResult.WRITTEN
    fhir: ConditionalFHIR = env["fhir"]
    assert fhir.count("DocumentReference") == 1
    assert fhir.count("Practitioner") == 1  # same NPI, one referrer


def test_invalid_npi_is_requested_unless_a_reviewer_fixed_it(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
        extraction = session.execute(
            select(Extraction).where(Extraction.document_id == doc_id)
        ).scalar_one()
        extraction.validation = {
            "format": "1",
            "fields": [
                {
                    "path": "referrer.npi",
                    "has_value": True,
                    "check": {"status": "invalid", "code": "npi_check_digit"},
                }
            ],
        }
    items = [i["item"] for i in draft(env, doc_id)["segments"][0]["items"]]
    assert "referrer_npi" in items
    env["http"].put(
        f"/v1/documents/{doc_id}/segments/1/fields/referrer.npi",
        json={"value": "1245319599"},
        headers=env["token"]("rev"),
    )
    items = [i["item"] for i in draft(env, doc_id)["segments"][0]["items"]]
    assert "referrer_npi" not in items


def test_requests_are_validated_and_permissioned(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
    key = str(uuid.uuid4())
    bad_item = request(env, doc_id, key, items=["nope"])
    assert bad_item.status_code == 422
    assert bad_item.json()["detail"] == {"reason": "invalid_request", "problems": ["unknown_item"]}
    no_segment = request(env, doc_id, key, items=["insurance"], segment_no=9)
    assert no_segment.status_code == 404
    unauthenticated = env["http"].get(f"/v1/documents/{doc_id}/outreach")
    assert unauthenticated.status_code == 401
    no_role = env["http"].get(f"/v1/documents/{doc_id}/outreach", headers=env["token"]("nobody"))
    assert no_role.status_code == 403
    missing_key = env["http"].post(
        f"/v1/documents/{doc_id}/outreach",
        json={"segment_no": 1, "items": ["insurance"], "letter": "x"},
        headers=env["token"]("rev"),
    )
    assert missing_key.status_code == 422
    unknown = env["http"].post(f"/v1/outreach/{uuid.uuid4()}/sent", headers=env["token"]("rev"))
    assert unknown.status_code == 404

    ok = request(env, doc_id, key, items=["insurance"])
    assert ok.status_code == 200
    with session_scope(session_factory) as session:
        other = seed(session, env["store"])
    reused = request(env, other, key, items=["insurance"])
    assert reused.status_code == 409
    assert reused.json()["detail"]["reason"] == "idempotency_key_reused"


def test_someone_elses_document_is_refused(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        doc.assigned_to, doc.assigned_at = "rev2", dt.datetime.now(dt.UTC)
    refused = request(env, doc_id, str(uuid.uuid4()), items=["insurance"])
    assert refused.status_code == 409
    assert refused.json()["detail"]["reason"] == "assigned_to_other"


def test_kill_switch_retry_and_permanent_failure(
    env: dict[str, Any], session_factory: sessionmaker[Session], relay: OutreachRelay
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
    request(env, doc_id, str(uuid.uuid4()), items=["insurance"])
    with session_scope(session_factory) as session:
        set_flag(session, WRITES_PAUSED, True, actor="test")
    assert relay.run_once() is RelayResult.PAUSED
    with session_scope(session_factory) as session:
        set_flag(session, WRITES_PAUSED, False, actor="test")

    fhir: ConditionalFHIR = env["fhir"]
    fhir.lose_response_once = True
    assert relay.run_once() is RelayResult.RETRY_SCHEDULED
    due_now(session_factory)
    assert relay.run_once() is RelayResult.WRITTEN
    assert fhir.count("CommunicationRequest") == 1  # the lost response created nothing twice

    request(env, doc_id, str(uuid.uuid4()), items=["clinical_notes"])
    fhir.fail_next = [FHIRUnavailableError("ReadTimeout"), FHIRError("rejected")]
    assert relay.run_once() is RelayResult.RETRY_SCHEDULED
    due_now(session_factory)
    assert relay.run_once() is RelayResult.FAILED
    with session_scope(session_factory) as session:
        states = sorted(r.state for r in session.execute(select(OutreachRequest)).scalars())
        assert states == ["failed", "written"]
        actions = set(session.execute(select(AuditEvent.action)).scalars())
        assert "outreach.write_failed" in actions


def test_a_crashed_writer_is_taken_over_after_its_lease(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
    request(env, doc_id, str(uuid.uuid4()), items=["insurance"])
    with session_scope(session_factory) as session:
        row = session.execute(select(OutreachRequest)).scalar_one()
        row.state, row.locked_by, row.attempts = "sending", "dead-worker", 1
        row.locked_at = func.now() - dt.timedelta(minutes=10)  # type: ignore[assignment]
    survivor = OutreachRelay(
        session_factory=session_factory, fhir=env["fhir"], store=env["store"], worker_id="o2"
    )
    assert survivor.run_once() is RelayResult.WRITTEN
    with session_scope(session_factory) as session:
        row = session.execute(select(OutreachRequest)).scalar_one()
        assert (row.state, row.attempts) == ("written", 2)
