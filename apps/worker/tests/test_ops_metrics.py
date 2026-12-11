"""Operations metrics (F16) over seeded documents in Postgres. Synthetic values only."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import FhirWrite, InboundDocument, ReviewerEdit
from faxfhir_platform.ops_metrics import operations_metrics
from faxfhir_platform.storage import InMemoryObjectStore

from .review_seed import seed

pytestmark = pytest.mark.integration

NOW = dt.datetime(2026, 12, 10, 12, 0, tzinfo=dt.UTC)
SINCE = NOW - dt.timedelta(days=2)


def doc(
    session: Session,
    store: InMemoryObjectStore,
    *,
    received: dt.datetime,
    state: str = "READY_FOR_REVIEW",
    decided: dt.datetime | None = None,
    priority: str = "routine",
    attention: str | None = None,
    sla_due: dt.datetime | None = None,
) -> uuid.UUID:
    doc_id = seed(session, store)
    row = session.get(InboundDocument, doc_id)
    assert row is not None
    row.received_at = received
    row.state = state
    row.priority = priority
    row.attention_reason = attention
    row.sla_due_at = sla_due
    if decided is not None:
        row.reviewed_at, row.reviewed_by = decided, "rev"
        if state == "REJECTED":
            row.reject_reason = "not_a_referral"
    session.flush()
    return doc_id


def edit(session: Session, doc_id: uuid.UUID, path: str) -> None:
    session.add(
        ReviewerEdit(
            document_id=doc_id, segment_no=1, field_path=path, before=None, after="x", editor="rev"
        )
    )


def metrics(factory: sessionmaker[Session]) -> dict[str, Any]:
    with session_scope(factory) as session:
        return operations_metrics(session, since=SINCE, now=NOW)


def test_empty_window(session_factory: sessionmaker[Session]) -> None:
    body = metrics(session_factory)
    assert [d["date"] for d in body["volume_by_day"]] == ["2026-12-08", "2026-12-09", "2026-12-10"]
    assert all(d["received"] == 0 for d in body["volume_by_day"])
    assert body["auto_draft"]["rate"] is None
    assert body["edits"]["field_edit_rate"] is None
    assert body["turnaround"]["received_to_decision"] == {
        "count": 0,
        "p50_ms": None,
        "p90_ms": None,
    }
    assert body["backlog"]["urgent_open"] == 0


def test_volume_turnaround_auto_draft_edits_and_backlog(
    session_factory: sessionmaker[Session],
) -> None:
    store = InMemoryObjectStore()
    hour = dt.timedelta(hours=1)
    day1 = dt.datetime(2026, 12, 9, 9, 0, tzinfo=dt.UTC)
    with session_scope(session_factory) as session:
        approved = doc(session, store, received=day1, state="WRITTEN", decided=day1 + hour)
        doc(
            session,
            store,
            received=day1,
            state="APPROVED",
            decided=day1 + 3 * hour,
            attention="low_confidence",
        )
        doc(session, store, received=NOW - hour, state="REJECTED", decided=NOW - hour / 2)
        doc(
            session,
            store,
            received=NOW - 5 * hour,
            priority="urgent",
            attention="needs_refax",
            state="NEEDS_ATTENTION",
            sla_due=NOW - hour,
        )
        doc(session, store, received=NOW - 2 * hour, priority="stat", sla_due=NOW + hour)
        doc(session, store, received=NOW - hour, state="EXTRACTED")  # still in the pipeline
        doc(session, store, received=SINCE - hour, state="WRITTEN", decided=SINCE)  # too old
        session.add(
            FhirWrite(
                idempotency_key=uuid.uuid4(),
                document_id=approved,
                approved_by="rev",
                approved_at=day1 + hour,
                request={},
                state="written",
                written_at=day1 + 2 * hour,
                resource_ids={},
                fhir_server="fake",
            )
        )
        edit(session, approved, "patient.birth_date")
        edit(session, approved, "patient.birth_date")  # the same field twice counts once
        edit(session, approved, "referral.service")  # the model left it empty

    body = metrics(session_factory)
    volume = {d["date"]: d for d in body["volume_by_day"]}
    assert volume["2026-12-09"] == {
        "date": "2026-12-09",
        "received": 2,
        "approved": 2,
        "rejected": 0,
    }
    assert volume["2026-12-10"] == {
        "date": "2026-12-10",
        "received": 4,
        "approved": 0,
        "rejected": 1,
    }
    # received before the window, decided inside it: counted on its decision day only
    assert volume["2026-12-08"] == {
        "date": "2026-12-08",
        "received": 0,
        "approved": 1,
        "rejected": 0,
    }

    decision = body["turnaround"]["received_to_decision"]
    assert decision["count"] == 3
    assert decision["p50_ms"] == 3_600_000
    written = body["turnaround"]["received_to_written"]
    assert (written["count"], written["p50_ms"]) == (1, 7_200_000)

    assert body["auto_draft"] == {"reached_review": 5, "auto_drafted": 3, "rate": 0.6}

    edits = body["edits"]
    assert edits["approved_documents"] == 2
    assert edits["edited_fields"] == 2
    assert edits["documents_with_edits_rate"] == 0.5
    assert 0 < edits["field_edit_rate"] < 1

    assert body["backlog"] == {
        "open": 2,
        "open_overdue": 1,
        "urgent_open": 2,
        "urgent_overdue": 1,
        "oldest_urgent_age_minutes": 300,
    }


def test_operations_endpoint_needs_metrics_permission(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        seed(session, env["store"], state="READY_FOR_REVIEW")
    http = env["http"]
    assert http.get("/v1/metrics/operations").status_code == 401
    assert http.get("/v1/metrics/operations", headers=env["token"]("rev")).status_code == 403
    sup = env["token"]("sup")
    assert http.get("/v1/metrics/operations?days=0", headers=sup).status_code == 422
    body = http.get("/v1/metrics/operations?days=1", headers=sup).json()
    assert len(body["volume_by_day"]) == 2
    assert body["volume_by_day"][-1]["received"] == 1
    assert body["backlog"]["urgent_open"] == 1
    assert body["auto_draft"]["reached_review"] == 1
    assert set(body["cost"]) >= {"documents", "per_document_p50_usd"}
    assert "Quillfeather" not in str(body)
