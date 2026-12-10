"""Review to FHIR write, end to end without a FHIR server (integration).

API (detail, edit, approve, reject, kill switch) plus the worker's outbox relay,
against a fake server that implements conditional create semantics.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import (
    AuditEvent,
    Extraction,
    FhirWrite,
    InboundDocument,
    ReviewerEdit,
)
from faxfhir_platform.fhir import FHIRError, FHIRUnavailableError
from faxfhir_platform.flags import WRITES_PAUSED, set_flag
from faxfhir_worker.relay import RelayResult, WriteRelay

from .fhir_fakes import ConditionalFHIR
from .review_seed import ORIGINAL, PNG, result_json, seed

pytestmark = pytest.mark.integration


# --------------------------------------------------------------------------- fakes


# --------------------------------------------------------------------------- fixtures


def version(factory: sessionmaker[Session], doc_id: uuid.UUID) -> int:
    with session_scope(factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        return doc.state_version


def state(factory: sessionmaker[Session], doc_id: uuid.UUID) -> str:
    with session_scope(factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        return doc.state


def approve(
    env: dict[str, Any],
    doc_id: uuid.UUID,
    v: int,
    *,
    key: uuid.UUID | None = None,
    who: str = "rev",
    patients: list[dict[str, Any]] | None = None,
) -> Any:
    return env["http"].post(
        f"/v1/documents/{doc_id}/approve",
        json={"state_version": v, "patients": patients or []},
        headers={**env["token"](who), "Idempotency-Key": str(key or uuid.uuid4())},
    )


def due_now(factory: sessionmaker[Session]) -> None:
    with session_scope(factory) as session:
        for row in session.execute(select(FhirWrite)).scalars():
            row.next_attempt_at = func.now() - dt.timedelta(seconds=1)  # type: ignore[assignment]


# --------------------------------------------------------------------------- tests


def test_detail_edit_approve_and_write(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
    http, rev = env["http"], env["token"]("rev")

    detail = http.get(f"/v1/documents/{doc_id}", headers=rev).json()
    fields = {f["path"]: f for f in detail["segments"][0]["fields"]}
    assert fields["patient.birth_date"]["value"] == "1961-04-02"
    assert fields["patient.birth_date"]["highlight"] is True
    assert fields["patient.birth_date"]["evidence"][0]["page"] == 1
    assert len(fields["patient.birth_date"]["evidence"][0]["bbox"]) == 4
    assert detail["pages"][0]["page_no"] == 1
    image = http.get(f"/v1/documents/{doc_id}/pages/1/image", headers=rev)
    assert (image.status_code, image.content, image.headers["cache-control"]) == (
        200,
        PNG,
        "private, no-store",
    )
    original = http.get(f"/v1/documents/{doc_id}/original", headers=rev)
    assert (original.status_code, original.content) == (200, ORIGINAL)
    assert original.headers["content-type"].startswith("application/pdf")
    assert original.headers["cache-control"] == "private, no-store"
    assert http.get(f"/v1/documents/{doc_id}/original").status_code == 401
    missing = http.get(f"/v1/documents/{uuid.uuid4()}/original", headers=rev)
    assert missing.status_code == 404

    edit = http.put(
        f"/v1/documents/{doc_id}/segments/1/fields/patient.given_name",
        json={"value": "  Aurelia  Mae "},
        headers=rev,
    )
    assert edit.json() == {
        "field_path": "patient.given_name",
        "value": "Aurelia Mae",
        "changed": True,
    }
    bad = http.put(
        f"/v1/documents/{doc_id}/segments/1/fields/patient.birth_date",
        json={"value": "02/04/61"},
        headers=rev,
    )
    assert bad.status_code == 422
    assert bad.json() == {"detail": {"reason": "invalid_date"}}
    after = http.get(f"/v1/documents/{doc_id}", headers=rev).json()
    given = next(f for f in after["segments"][0]["fields"] if f["path"] == "patient.given_name")
    assert (given["value"], given["model_value"], given["edited"]) == (
        "Aurelia Mae",
        "Aurelia",
        True,
    )
    assert after["assigned_to"] == "rev"  # editing claims the document

    key = uuid.uuid4()
    first = approve(env, doc_id, after["state_version"], key=key)
    assert first.json() == {"idempotency_key": str(key), "replayed": False}
    replay = approve(env, doc_id, after["state_version"], key=key)
    assert replay.json()["replayed"] is True
    other = approve(env, doc_id, after["state_version"])
    assert other.status_code == 409
    assert other.json()["detail"]["reason"] == "already_approved"
    assert state(session_factory, doc_id) == "APPROVED"

    assert env["relay"].run_once() is RelayResult.WRITTEN
    assert env["relay"].run_once() is RelayResult.IDLE
    assert state(session_factory, doc_id) == "WRITTEN"
    fhir: ConditionalFHIR = env["fhir"]
    assert (fhir.count("Patient"), fhir.count("ServiceRequest"), fhir.count("Provenance")) == (
        1,
        1,
        1,
    )
    with session_scope(session_factory) as session:
        write = session.execute(select(FhirWrite)).scalar_one()
        assert write.state == "written"
        assert write.created_count == len(write.resource_ids or {})
        assert write.bundle_hash is not None
        assert len(write.bundle_hash) == 64
        assert write.bundle_version == "2"
        actions = (
            session.execute(select(AuditEvent.action).order_by(AuditEvent.seq)).scalars().all()
        )
        assert {"review.field_edited", "review.approved", "fhir.written"} <= set(actions)
        assert verify_chain(session).ok
        edit_row = session.execute(select(ReviewerEdit)).scalar_one()
        assert (edit_row.before, edit_row.after) == ("Aurelia", "Aurelia Mae")
    status = env["http"].get(f"/v1/documents/{doc_id}", headers=rev).json()["write"]
    assert status["state"] == "written"


def test_second_reading_is_shown_but_never_written(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
        session.execute(
            update(Extraction)
            .where(Extraction.document_id == doc_id)
            .values(
                second_read={
                    "prompt": "verify_identifiers/v1",
                    "fields": {
                        "patient.given_name": {"verdict": "differs", "value": "Zebulon"},
                        "patient.family_name": {"verdict": "agrees", "value": None},
                    },
                }
            )
        )
    detail = env["http"].get(f"/v1/documents/{doc_id}", headers=env["token"]("rev")).json()
    fields = {f["path"]: f for f in detail["segments"][0]["fields"]}
    given = fields["patient.given_name"]
    assert (given["value"], given["second_reading"]) == ("Aurelia", "Zebulon")
    assert fields["patient.family_name"]["second_reading"] is None
    assert fields["patient.birth_date"]["second_reading"] is None

    approve(env, doc_id, version(session_factory, doc_id))
    assert env["relay"].run_once() is RelayResult.WRITTEN
    bundle = str(env["fhir"].last_bundle)
    assert "Aurelia" in bundle
    assert "Zebulon" not in bundle


def test_lost_response_is_replayed_without_duplicates(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
    approve(env, doc_id, version(session_factory, doc_id))
    fhir: ConditionalFHIR = env["fhir"]
    fhir.lose_response_once = True
    assert env["relay"].run_once() is RelayResult.RETRY_SCHEDULED
    assert state(session_factory, doc_id) == "WRITING"
    due_now(session_factory)
    assert env["relay"].run_once() is RelayResult.WRITTEN
    assert fhir.transactions == 2
    assert fhir.last_bundle is not None
    (document,) = [
        e["resource"]
        for e in fhir.last_bundle["entry"]
        if e["resource"]["resourceType"] == "DocumentReference"
    ]
    attachment = document["content"][0]["attachment"]
    assert attachment["url"] == f"http://localhost:3100/api/v1/documents/{doc_id}/original"
    assert attachment["size"] == len(ORIGINAL)
    assert not any(e["resource"]["resourceType"] == "Binary" for e in fhir.last_bundle["entry"])
    assert (fhir.count("Patient"), fhir.count("ServiceRequest"), fhir.count("Provenance")) == (
        1,
        1,
        1,
    )
    with session_scope(session_factory) as session:
        write = session.execute(select(FhirWrite)).scalar_one()
        assert (write.created_count, write.existing_count) == (0, len(write.resource_ids or {}))


def test_kill_switch_holds_writes_without_using_attempts(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
    approve(env, doc_id, version(session_factory, doc_id))
    http = env["http"]
    assert (
        http.put(
            "/v1/writes/paused", json={"paused": True}, headers=env["token"]("rev")
        ).status_code
        == 403
    )
    assert http.put(
        "/v1/writes/paused", json={"paused": True}, headers=env["token"]("sup")
    ).json() == {"paused": True}
    assert env["relay"].run_once() is RelayResult.PAUSED
    assert env["fhir"].transactions == 0
    assert http.get("/v1/writes", headers=env["token"]("rev")).json() == {
        "paused": True,
        "counts": {"pending": 1, "sending": 0, "written": 0, "failed": 0},
    }
    with session_scope(session_factory) as session:
        assert session.execute(select(FhirWrite.attempts)).scalar_one() == 0
    http.put("/v1/writes/paused", json={"paused": False}, headers=env["token"]("sup"))
    assert env["relay"].run_once() is RelayResult.WRITTEN


def test_switch_flipped_mid_attempt_releases_the_claim(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
    approve(env, doc_id, version(session_factory, doc_id))
    relay: WriteRelay = env["relay"]
    original = relay._approval

    def pause_then_build(claimed: Any) -> Any:
        with session_scope(session_factory) as session:
            set_flag(session, WRITES_PAUSED, True, actor="test")
        return original(claimed)

    relay._approval = pause_then_build  # type: ignore[method-assign]
    assert relay.run_once() is RelayResult.PAUSED
    assert env["fhir"].transactions == 0
    with session_scope(session_factory) as session:
        write = session.execute(select(FhirWrite)).scalar_one()
        assert (write.state, write.attempts, write.locked_by) == ("pending", 0, None)


def test_permanent_failure_and_supervisor_retry(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
    approve(env, doc_id, version(session_factory, doc_id))
    env["fhir"].fail_next = [FHIRError("FHIR server returned 422")]
    assert env["relay"].run_once() is RelayResult.FAILED
    assert state(session_factory, doc_id) == "WRITE_FAILED"
    http = env["http"]
    failed = http.get("/v1/writes/failed", headers=env["token"]("sup")).json()["items"]
    assert [f["document_id"] for f in failed] == [str(doc_id)]
    assert failed[0]["last_error"] == "FHIRError"
    assert (
        http.post(f"/v1/documents/{doc_id}/retry-write", headers=env["token"]("rev")).status_code
        == 403
    )
    assert http.post(f"/v1/documents/{doc_id}/retry-write", headers=env["token"]("sup")).json() == {
        "state": "pending"
    }
    assert env["relay"].run_once() is RelayResult.WRITTEN
    assert state(session_factory, doc_id) == "WRITTEN"
    again = http.post(f"/v1/documents/{doc_id}/retry-write", headers=env["token"]("sup"))
    assert again.status_code == 409


def test_transient_failures_exhaust_into_write_failed(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
        session.flush()
    approve(env, doc_id, version(session_factory, doc_id))
    with session_scope(session_factory) as session:
        session.execute(select(FhirWrite)).scalar_one().max_attempts = 2
    env["fhir"].fail_next = [FHIRUnavailableError("503"), FHIRUnavailableError("503")]
    assert env["relay"].run_once() is RelayResult.RETRY_SCHEDULED
    due_now(session_factory)
    assert env["relay"].run_once() is RelayResult.FAILED
    assert state(session_factory, doc_id) == "WRITE_FAILED"


def test_crashed_sender_is_taken_over_after_the_lease(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
    approve(env, doc_id, version(session_factory, doc_id))
    with session_scope(session_factory) as session:
        row = session.execute(select(FhirWrite)).scalar_one()
        row.state, row.locked_by, row.attempts = "sending", "dead-worker", 1
        row.locked_at = func.now() - dt.timedelta(minutes=10)  # type: ignore[assignment]
    assert env["relay"].run_once() is RelayResult.WRITTEN
    with session_scope(session_factory) as session:
        assert session.execute(select(FhirWrite.attempts)).scalar_one() == 2


def test_possible_duplicate_needs_a_candidate_choice(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"], decision="possible_duplicate")
    v = version(session_factory, doc_id)
    blocked = approve(env, doc_id, v)
    assert blocked.status_code == 422
    assert blocked.json()["detail"] == {
        "reason": "approval_blocked",
        "problems": ["segment:1:patient_choice_required"],
    }
    outsider = approve(env, doc_id, v, patients=[{"segment_no": 1, "existing_id": "pat-999"}])
    assert outsider.json()["detail"]["problems"] == ["segment:1:patient_not_a_candidate"]
    ok = approve(env, doc_id, v, patients=[{"segment_no": 1, "existing_id": "pat-2"}])
    assert ok.status_code == 200
    assert env["relay"].run_once() is RelayResult.WRITTEN
    assert env["fhir"].count("Patient") == 0  # linked to the chosen existing patient


def test_new_patient_without_required_fields_is_blocked(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"], result=result_json(patient={}))
    blocked = approve(env, doc_id, version(session_factory, doc_id))
    assert blocked.json()["detail"]["problems"] == [
        "segment:1:patient.given_name:required",
        "segment:1:patient.family_name:required",
        "segment:1:patient.birth_date:required",
    ]


def test_reject_stale_and_ownership_guards(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
    http = env["http"]
    v = version(session_factory, doc_id)
    http.post(f"/v1/documents/{doc_id}/claim", headers=env["token"]("rev"))
    taken = http.post(
        f"/v1/documents/{doc_id}/reject",
        json={"state_version": v, "reason": "duplicate"},
        headers=env["token"]("rev2"),
    )
    assert taken.json()["detail"]["reason"] == "assigned_to_other"
    stale = approve(env, doc_id, v + 5)
    assert stale.json()["detail"]["reason"] == "stale"
    bad_reason = http.post(
        f"/v1/documents/{doc_id}/reject",
        json={"state_version": v, "reason": "because"},
        headers=env["token"]("rev"),
    )
    assert bad_reason.status_code == 422
    rejected = http.post(
        f"/v1/documents/{doc_id}/reject",
        json={"state_version": v, "reason": "duplicate"},
        headers=env["token"]("rev"),
    )
    assert rejected.json() == {"state": "REJECTED", "reason": "duplicate"}
    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        assert (doc.state, doc.reject_reason, doc.reviewed_by) == ("REJECTED", "duplicate", "rev")
        assert session.execute(select(func.count()).select_from(FhirWrite)).scalar_one() == 0
    late = approve(env, doc_id, version(session_factory, doc_id))
    assert late.json()["detail"]["reason"] == "not_in_queue"
    assert (
        http.post(
            f"/v1/documents/{doc_id}/approve",
            json={"state_version": 0},
            headers=env["token"]("rev"),
        ).status_code
        == 422
    )


def test_target_without_staff_gets_a_logical_approver_reference(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    """HAPI FHIR holds no staff Practitioners: the approver is referenced by identifier."""
    with session_scope(session_factory) as session:
        doc_id = seed(session, env["store"])
    fhir: ConditionalFHIR = env["fhir"]
    fhir.hosts_staff_identity = False  # type: ignore[attr-defined]
    approve(env, doc_id, version(session_factory, doc_id), who="rev")
    assert env["relay"].run_once() is RelayResult.WRITTEN
    assert fhir.last_bundle is not None
    (provenance,) = [
        e["resource"]
        for e in fhir.last_bundle["entry"]
        if e["resource"]["resourceType"] == "Provenance"
    ]
    verifier = provenance["agent"][1]["who"]
    assert verifier == {
        "type": "Practitioner",
        "identifier": {"system": "urn:faxfhir:staff-practitioner", "value": "rev"},
    }
