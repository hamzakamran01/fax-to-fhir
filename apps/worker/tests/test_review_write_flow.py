"""Review to FHIR write, end to end without a FHIR server (integration).

API (detail, edit, approve, reject, kill switch) plus the worker's outbox relay,
against a fake server that implements conditional create semantics.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.auth import StaticKeySource, TokenVerifier
from faxfhir_api.main import create_app
from faxfhir_api.settings import Settings
from faxfhir_core.providers import FHIRWriteResult
from faxfhir_core.rbac import Role
from faxfhir_core.schemas import ExtractionResult
from faxfhir_core.schemas.extraction import BoundingBox, Evidence, Extracted
from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import (
    AuditEvent,
    Extraction,
    FhirWrite,
    InboundDocument,
    Page,
    PatientMatch,
    ReviewerEdit,
)
from faxfhir_platform.fhir import FHIRError, FHIRUnavailableError
from faxfhir_platform.flags import WRITES_PAUSED, set_flag
from faxfhir_platform.staff import grant_role
from faxfhir_platform.storage import InMemoryObjectStore
from faxfhir_worker.relay import RelayResult, WriteRelay

pytestmark = pytest.mark.integration

ORIGINAL = b"%PDF-1.7\n% synthetic referral for the write flow\n"
PNG = b"\x89PNG\r\n\x1a\nsynthetic"


# --------------------------------------------------------------------------- fakes


class ConditionalFHIR:
    """Conditional create semantics: one resource per ifNoneExist, replays return it."""

    name = "fake-fhir"

    def __init__(self) -> None:
        self.by_condition: dict[str, str] = {}
        self.transactions = 0
        self.binaries = 0
        self.fail_next: list[Exception] = []
        self.lose_response_once = False

    def upload_binary(self, *, content_type: str, data: bytes) -> str:
        self.binaries += 1
        return f"Binary/b{self.binaries}"

    def transact(self, *, bundle: dict[str, Any], idempotency_key: str) -> FHIRWriteResult:
        if self.fail_next:
            raise self.fail_next.pop(0)
        self.transactions += 1
        ids: dict[str, str] = {}
        created = 0
        for entry in bundle["entry"]:
            resource = entry["resource"]["resourceType"]
            condition = f"{resource}?{entry['request']['ifNoneExist']}"
            if condition not in self.by_condition:
                self.by_condition[condition] = f"{resource}/{len(self.by_condition) + 1}"
                created += 1
            ids[entry["fullUrl"]] = self.by_condition[condition]
        if self.lose_response_once:
            self.lose_response_once = False
            raise FHIRUnavailableError("ReadTimeout")  # committed, but the reply was lost
        return FHIRWriteResult(
            idempotency_key=idempotency_key,
            resource_ids=ids,
            created=created > 0,
            created_count=created,
            existing_count=len(ids) - created,
        )

    def count(self, resource_type: str) -> int:
        return sum(1 for c in self.by_condition if c.startswith(f"{resource_type}?"))


# --------------------------------------------------------------------------- seeding


def ev(text: str, page: int = 1, y: float = 0.1) -> Evidence:
    return Evidence(page=page, bbox=BoundingBox(x0=0.1, y0=y, x1=0.4, y1=y + 0.03), raw_text=text)


def x(value: Any, text: str | None = None, y: float = 0.1) -> Extracted[Any]:
    return Extracted(value=value, confidence=0.93, evidence=ev(text or str(value), y=y))


def result_json(**overrides: Any) -> dict[str, Any]:
    result = ExtractionResult.model_validate(
        {
            "patient": {
                "given_name": x("Aurelia", y=0.10),
                "family_name": x("Quillfeather", y=0.14),
                "birth_date": x(dt.date(1961, 4, 2), "04/02/1961", y=0.18),
                "sex": x("female", "F", y=0.22),
            },
            "coverage": {"payer_name": x("Aetna", y=0.3), "member_id": x("XQZ123456789", y=0.34)},
            "referrer": {"name": x("Dr. Synthetic Example", y=0.4), "npi": x("1234567893", y=0.44)},
            "referral": {
                "specialty": x("Cardiology", y=0.5),
                "reason_text": x("Palpitations", y=0.54),
                "reason_icd10": (x("R00.2", y=0.58),),
                "priority": x("urgent", "URGENT", y=0.62),
            },
            **overrides,
        }
    )
    return result.model_dump(mode="json")


def seed(
    session: Session,
    store: InMemoryObjectStore,
    *,
    decision: str = "new",
    state: str = "READY_FOR_REVIEW",
    result: dict[str, Any] | None = None,
) -> uuid.UUID:
    doc_id = uuid.uuid4()
    sha = hashlib.sha256(ORIGINAL + doc_id.bytes).hexdigest()
    key = f"originals/{doc_id}.pdf"
    store.put(key=key, data=ORIGINAL, content_type="application/pdf")
    store.put(key=f"pages/{doc_id}-1.png", data=PNG, content_type="image/png")
    session.add(
        InboundDocument(
            id=doc_id,
            source="webhook",
            sha256=sha,
            storage_key=key,
            content_type="application/pdf",
            size_bytes=len(ORIGINAL),
            page_count=1,
            state=state,
            priority="urgent",
            sla_due_at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=4),
            routing={
                "format": "1",
                "reasons": [],
                "segments": [
                    {
                        "segment_no": 1,
                        "fields": [
                            {
                                "path": "patient.birth_date",
                                "confidence": 0.71,
                                "critical": True,
                                "highlight": True,
                                "reason": "low_confidence",
                            }
                        ],
                    }
                ],
            },
        )
    )
    session.flush()
    session.add(
        Page(
            document_id=doc_id,
            page_no=1,
            sha256=hashlib.sha256(PNG + doc_id.bytes).hexdigest(),
            image_key=f"pages/{doc_id}-1.png",
            doc_type="referral_form",
            segment_no=1,
        )
    )
    session.add(
        Extraction(
            document_id=doc_id,
            segment_no=1,
            schema_version="0.1.0",
            prompt_id="extract",
            prompt_version="1",
            provider="fake",
            model="fake-1",
            input_tokens=1,
            output_tokens=1,
            cost_usd=0,
            latency_ms=1,
            result=result or result_json(),
            checks={},
        )
    )
    session.flush()
    candidates = [{"fhir_id": "pat-1", "score": 0.97, "features": {}}]
    if decision == "possible_duplicate":
        candidates.append({"fhir_id": "pat-2", "score": 0.95, "features": {}})
    session.add(
        PatientMatch(
            document_id=doc_id,
            segment_no=1,
            matcher_version="1",
            fhir_server="fake",
            decision=decision,
            best_fhir_id="pat-1" if decision in ("existing", "possible_duplicate") else None,
            best_score=0.97 if decision != "new" else None,
            candidates=candidates if decision != "new" else [],
            candidate_count=len(candidates) if decision != "new" else 0,
            query_count=4,
            search_truncated=False,
        )
    )
    return doc_id


# --------------------------------------------------------------------------- fixtures


@pytest.fixture
def env(session_factory: sessionmaker[Session]) -> Iterator[dict[str, Any]]:
    import time

    import jwt
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP384R1())
    verifier = TokenVerifier(
        StaticKeySource({"k": key.public_key()}), issuer="http://m/", client_ids=frozenset({"web"})
    )

    def token(pid: str) -> dict[str, str]:
        now = int(time.time())
        claims = {
            "iss": "http://m/",
            "sub": "s",
            "client_id": "web",
            "profile": f"Practitioner/{pid}",
            "iat": now,
            "exp": now + 600,
        }
        return {
            "Authorization": "Bearer "
            + jwt.encode(claims, key, algorithm="ES384", headers={"kid": "k"})
        }

    store = InMemoryObjectStore()
    with session_scope(session_factory) as session:
        for pid, role in (
            ("rev", Role.COORDINATOR),
            ("rev2", Role.COORDINATOR),
            ("sup", Role.SUPERVISOR),
        ):
            grant_role(session, pid, role, actor="test")
        set_flag(session, WRITES_PAUSED, False, actor="test")
    app = create_app(
        Settings(migrate_on_start=False),
        session_factory=session_factory,
        store=store,
        token_verifier=verifier,
    )
    fhir = ConditionalFHIR()
    relay = WriteRelay(session_factory=session_factory, fhir=fhir, store=store, worker_id="w1")
    with TestClient(app) as http:
        yield {"http": http, "token": token, "store": store, "fhir": fhir, "relay": relay}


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
        assert write.binary_reference == "Binary/b1"
        actions = (
            session.execute(select(AuditEvent.action).order_by(AuditEvent.seq)).scalars().all()
        )
        assert {"review.field_edited", "review.approved", "fhir.written"} <= set(actions)
        assert verify_chain(session).ok
        edit_row = session.execute(select(ReviewerEdit)).scalar_one()
        assert (edit_row.before, edit_row.after) == ("Aurelia", "Aurelia Mae")
    status = env["http"].get(f"/v1/documents/{doc_id}", headers=rev).json()["write"]
    assert status["state"] == "written"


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
    assert fhir.binaries == 1  # binary saved on the row, not uploaded twice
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
