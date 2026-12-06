"""Schema, migrations, document transitions and flags against a real Postgres."""

from __future__ import annotations

import hashlib
import uuid

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from faxfhir_core.ids import uuid7
from faxfhir_core.state import DocumentState
from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.migrate import downgrade, upgrade
from faxfhir_platform.db.models import AuditEvent, Base, InboundDocument
from faxfhir_platform.documents import IllegalTransitionError, StaleStateError, transition
from faxfhir_platform.flags import WRITES_PAUSED, get_flag, set_flag, writes_paused

pytestmark = pytest.mark.integration
S = DocumentState


def add_document(session: Session, *, seed: str = "a") -> InboundDocument:
    digest = hashlib.sha256(seed.encode()).hexdigest()
    doc = InboundDocument(
        id=uuid7(),
        source="upload",
        sha256=digest,
        storage_key=f"originals/{digest}.pdf",
        content_type="application/pdf",
        size_bytes=10,
    )
    session.add(doc)
    session.flush()
    session.refresh(doc)
    return doc


def test_models_match_migrations(db_engine: Engine) -> None:
    with db_engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_downgrade_and_upgrade_round_trip(db_url: str, db_engine: Engine) -> None:
    downgrade(db_url, "base")
    assert set(inspect(db_engine).get_table_names()) == {"alembic_version"}
    upgrade(db_url)
    tables = set(inspect(db_engine).get_table_names())
    assert {"inbound_documents", "pages", "jobs", "audit_events", "settings_flags"} <= tables


def test_sha256_is_unique(db_session: Session) -> None:
    add_document(db_session, seed="same")
    with pytest.raises(IntegrityError):
        add_document(db_session, seed="same")


def test_state_check_constraint_rejects_unknown_states(db_session: Session) -> None:
    doc = add_document(db_session)
    doc.state = "BOGUS"
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_transition_updates_state_version_and_audits(db_session: Session) -> None:
    doc = add_document(db_session)
    version = transition(
        db_session,
        document_id=doc.id,
        current=S.RECEIVED,
        target=S.NEEDS_ATTENTION,
        expected_version=0,
        actor="system:test",
        reason_code="needs_refax",
    )
    db_session.refresh(doc)
    assert (doc.state, doc.state_version, version) == ("NEEDS_ATTENTION", 1, 1)
    assert doc.attention_reason == "needs_refax"
    event = db_session.execute(select(AuditEvent)).scalar_one()
    assert event.detail == {
        "from_state": "RECEIVED",
        "to_state": "NEEDS_ATTENTION",
        "reason_code": "needs_refax",
    }
    assert verify_chain(db_session).ok


def test_transition_rejects_illegal_and_stale(db_session: Session) -> None:
    doc = add_document(db_session)
    with pytest.raises(IllegalTransitionError):
        transition(
            db_session,
            document_id=doc.id,
            current=S.RECEIVED,
            target=S.WRITING,
            expected_version=0,
            actor="system:test",
        )
    with pytest.raises(StaleStateError):
        transition(
            db_session,
            document_id=doc.id,
            current=S.RECEIVED,
            target=S.PREPARED,
            expected_version=7,
            actor="system:test",
        )
    with pytest.raises(StaleStateError):
        transition(
            db_session,
            document_id=uuid.uuid4(),
            current=S.RECEIVED,
            target=S.PREPARED,
            expected_version=0,
            actor="system:test",
        )


def test_kill_switch_defaults_off_and_is_audited(db_session: Session) -> None:
    assert get_flag(db_session, WRITES_PAUSED) is False
    assert not writes_paused(db_session)
    set_flag(db_session, WRITES_PAUSED, True, actor="user:supervisor-1")
    assert writes_paused(db_session)
    event = db_session.execute(select(AuditEvent)).scalar_one()
    assert (event.action, event.detail) == ("settings.flag_changed", {"flag": WRITES_PAUSED})


def test_kill_switch_fails_closed(db_session: Session) -> None:
    set_flag(db_session, WRITES_PAUSED, "garbage", actor="user:admin-1")
    assert writes_paused(db_session)
