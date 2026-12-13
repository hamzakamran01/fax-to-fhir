"""Review queue: ordering, filters, SLA badges, claim and reassignment (integration)."""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.main import create_app
from faxfhir_api.settings import Settings
from faxfhir_core.rbac import Role
from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import AuditEvent, Extraction, InboundDocument
from faxfhir_platform.queue import claim, enqueue, fail
from faxfhir_platform.staff import grant_role
from faxfhir_platform.storage import InMemoryObjectStore

from .auth_helpers import bearer, mint, verifier

pytestmark = pytest.mark.integration

NOW = dt.datetime.now(dt.UTC)


def add_document(
    session: Session,
    *,
    state: str,
    priority: str = "routine",
    due_in: dt.timedelta | None = dt.timedelta(hours=8),
    received_ago: dt.timedelta = dt.timedelta(hours=1),
    given: str | None = "Aurelia",
    family: str | None = "Quillfeather",
    highlights: int = 0,
    assigned_to: str | None = None,
) -> uuid.UUID:
    doc_id = uuid.uuid4()
    session.add(
        InboundDocument(
            id=doc_id,
            source="webhook",
            received_at=NOW - received_ago,
            sha256=hashlib.sha256(doc_id.bytes).hexdigest(),
            storage_key=f"documents/{doc_id}.pdf",
            content_type="application/pdf",
            size_bytes=100,
            page_count=2,
            state=state,
            priority=priority,
            sla_due_at=NOW + due_in if due_in is not None else None,
            attention_reason="patient_match:possible_duplicate"
            if state == "NEEDS_ATTENTION"
            else None,
            routing={
                "format": "1",
                "reasons": ["patient.birth_date:low_confidence"] if highlights else [],
                "segments": [
                    {
                        "segment_no": 1,
                        "fields": [{"path": f"f{i}", "highlight": True} for i in range(highlights)],
                    }
                ],
            },
            assigned_to=assigned_to,
            assigned_at=NOW if assigned_to else None,
        )
    )
    session.flush()
    if given or family:
        result: dict[str, Any] = {
            "patient": {"given_name": {"value": given}, "family_name": {"value": family}},
            "referral": {"specialty": {"value": "Cardiology"}},
        }
        session.add(
            Extraction(
                document_id=doc_id,
                segment_no=1,
                schema_version="1",
                prompt_id="extract",
                prompt_version="1",
                provider="fake",
                model="fake-1",
                input_tokens=1,
                output_tokens=1,
                cost_usd=Decimal("0.001"),
                latency_ms=1,
                result=result,
                checks={},
            )
        )
    return doc_id


@pytest.fixture
def queue(session_factory: sessionmaker[Session]) -> dict[str, uuid.UUID]:
    with session_scope(session_factory) as session:
        for pid, role in (
            ("p-coord", Role.COORDINATOR),
            ("p-coord2", Role.COORDINATOR),
            ("p-super", Role.SUPERVISOR),
            ("p-admin", Role.ADMIN),
        ):
            grant_role(session, pid, role, actor="test")
        ids = {
            "routine_late": add_document(
                session, state="READY_FOR_REVIEW", due_in=dt.timedelta(hours=-1)
            ),
            "routine_soon": add_document(
                session, state="READY_FOR_REVIEW", due_in=dt.timedelta(minutes=30)
            ),
            "stat": add_document(
                session,
                state="NEEDS_ATTENTION",
                priority="stat",
                highlights=2,
                due_in=dt.timedelta(hours=2),
            ),
            "urgent": add_document(
                session, state="READY_FOR_REVIEW", priority="urgent", given=None, family=None
            ),
            "mine": add_document(session, state="READY_FOR_REVIEW", assigned_to="p-coord"),
            "not_queued": add_document(session, state="EXTRACTED"),
        }
    return ids


@pytest.fixture
def http(session_factory: sessionmaker[Session]) -> TestClient:
    app = create_app(
        Settings(migrate_on_start=False),
        session_factory=session_factory,
        store=InMemoryObjectStore(),
        token_verifier=verifier(),
    )
    return TestClient(app)


def as_(who: str) -> dict[str, str]:
    return bearer(mint(who))


def test_queue_is_ordered_by_priority_then_sla(
    http: TestClient, queue: dict[str, uuid.UUID]
) -> None:
    response = http.get("/v1/queue", headers=as_("p-coord"))
    assert response.status_code == 200
    body = response.json()
    order = [i["document_id"] for i in body["items"]]
    expected = [queue[k] for k in ("stat", "urgent", "routine_late", "routine_soon", "mine")]
    assert order == [str(i) for i in expected]
    assert body["total"] == 5
    assert body["counts"] == {"NEEDS_ATTENTION": 1, "READY_FOR_REVIEW": 4}
    assert body["summary"] == {"overdue": 1, "due_soon": 1, "unassigned": 4, "mine": 1}
    first = body["items"][0]
    assert first["patient_name"] == "Aurelia Quillfeather"
    assert first["specialty"] == "Cardiology"
    assert first["highlight_count"] == 2
    assert first["attention_reason"] == "patient_match:possible_duplicate"
    assert body["items"][1]["patient_name"] is None
    badges = {i["document_id"]: i["sla_status"] for i in body["items"]}
    assert badges[str(queue["routine_late"])] == "overdue"
    assert badges[str(queue["routine_soon"])] == "due_soon"
    assert badges[str(queue["stat"])] == "on_track"


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("state=NEEDS_ATTENTION", ["stat"]),
        ("priority=urgent&priority=stat", ["stat", "urgent"]),
        ("sla=overdue&sla=due_soon", ["routine_late", "routine_soon"]),
        ("assigned=me", ["mine"]),
        ("assigned=unassigned&priority=routine", ["routine_late", "routine_soon"]),
        ("limit=2&offset=1", ["urgent", "routine_late"]),
    ],
)
def test_queue_filters(
    http: TestClient, queue: dict[str, uuid.UUID], query: str, expected: list[str]
) -> None:
    body = http.get(f"/v1/queue?{query}", headers=as_("p-coord")).json()
    assert [i["document_id"] for i in body["items"]] == [str(queue[k]) for k in expected]


def test_queue_refuses_non_queue_states_and_admins(
    http: TestClient, queue: dict[str, uuid.UUID]
) -> None:
    assert http.get("/v1/queue?state=EXTRACTED", headers=as_("p-coord")).status_code == 422
    assert http.get("/v1/queue", headers=as_("p-admin")).status_code == 403
    assert http.get("/v1/queue").status_code == 401


def test_claim_is_idempotent_and_exclusive(
    http: TestClient, queue: dict[str, uuid.UUID], session_factory: sessionmaker[Session]
) -> None:
    url = f"/v1/documents/{queue['stat']}/claim"
    first = http.post(url, headers=as_("p-coord"))
    assert first.json() == {"assigned_to": "p-coord", "changed": True}
    assert http.post(url, headers=as_("p-coord")).json()["changed"] is False
    taken = http.post(url, headers=as_("p-coord2"))
    assert taken.status_code == 409
    assert taken.json() == {"detail": {"reason": "assigned_to_other"}}
    assert (
        http.post(f"/v1/documents/{queue['not_queued']}/claim", headers=as_("p-coord")).status_code
        == 409
    )
    assert (
        http.post(f"/v1/documents/{uuid.uuid4()}/claim", headers=as_("p-coord")).status_code == 404
    )
    with session_scope(session_factory) as session:
        event = session.execute(
            select(AuditEvent).where(AuditEvent.action == "document.assigned")
        ).scalar_one()
        assert (event.actor, event.detail) == ("Practitioner/p-coord", {"assignee": "p-coord"})


def test_supervisor_reassigns_and_releases(
    http: TestClient, queue: dict[str, uuid.UUID], session_factory: sessionmaker[Session]
) -> None:
    url = f"/v1/documents/{queue['mine']}/assign"
    assert (
        http.post(url, json={"practitioner_id": "p-coord2"}, headers=as_("p-coord")).status_code
        == 403
    )
    moved = http.post(
        url, json={"practitioner_id": "Practitioner/p-coord2"}, headers=as_("p-super")
    )
    assert moved.json() == {"assigned_to": "p-coord2", "changed": True}
    to_admin = http.post(url, json={"practitioner_id": "p-admin"}, headers=as_("p-super"))
    assert to_admin.status_code == 422
    assert to_admin.json()["detail"]["reason"] == "assignee_cannot_review"
    bad = http.post(url, json={"practitioner_id": "bad id!"}, headers=as_("p-super"))
    assert bad.status_code == 422
    released = http.post(url, json={"practitioner_id": None}, headers=as_("p-super"))
    assert released.json() == {"assigned_to": None, "changed": True}
    with session_scope(session_factory) as session:
        doc = session.get(InboundDocument, queue["mine"])
        assert doc is not None
        assert (doc.assigned_to, doc.assigned_at) == (None, None)
        actions = (
            session.execute(
                select(AuditEvent.action)
                .where(AuditEvent.action.like("document.%"))
                .order_by(AuditEvent.seq)
            )
            .scalars()
            .all()
        )
        assert actions == ["document.assigned", "document.released"]
        assert verify_chain(session).ok


def test_supervisor_replays_a_stuck_document(
    http: TestClient, queue: dict[str, uuid.UUID], session_factory: sessionmaker[Session]
) -> None:
    doc = queue["not_queued"]  # EXTRACTED, its validate job about to die
    with session_scope(session_factory) as session:
        enqueue(session, document_id=doc, stage="validate", stage_version="1", max_attempts=1)
        job = claim(session, worker_id="w", stages=["validate"])
        assert job is not None
        fail(session, job, error="TimeoutError")

    assert http.get("/v1/pipeline/stuck", headers=as_("p-coord")).status_code == 403
    stuck = http.get("/v1/pipeline/stuck", headers=as_("p-super")).json()["items"]
    assert [(i["document_id"], i["stage"], i["last_error"]) for i in stuck] == [
        (str(doc), "validate", "TimeoutError")
    ]

    assert http.post(f"/v1/documents/{doc}/replay", headers=as_("p-coord")).status_code == 403
    done = http.post(f"/v1/documents/{doc}/replay", headers=as_("p-super"))
    assert done.status_code == 200
    assert done.json() == {"requeued": ["validate"]}
    again = http.post(f"/v1/documents/{doc}/replay", headers=as_("p-super"))
    assert (again.status_code, again.json()["detail"]["reason"]) == (409, "not_dead")
    missing = http.post(f"/v1/documents/{uuid.uuid4()}/replay", headers=as_("p-super"))
    assert missing.status_code == 404
    assert http.get("/v1/pipeline/stuck", headers=as_("p-super")).json()["items"] == []
