"""Ingest routes. Unit tests run without a database; integration tests use Postgres."""

from __future__ import annotations

import threading
import time
from email.message import EmailMessage

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.ingest import extract_email_attachments
from faxfhir_api.main import create_app
from faxfhir_api.settings import Settings
from faxfhir_core.ingest import SIGNATURE_HEADER, TIMESTAMP_HEADER, sign
from faxfhir_core.rbac import Role
from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import AuditEvent, InboundDocument, Job
from faxfhir_platform.staff import grant_role
from faxfhir_platform.storage import InMemoryObjectStore

from .auth_helpers import bearer, mint, verifier

SECRET = "test-webhook-secret"
PDF = b"%PDF-1.7\n% synthetic referral for tests\n"
TIFF = b"II*\x00" + b"\x00" * 32


def settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "webhook_secrets": SecretStr(f"old-secret, {SECRET}"),
        "max_upload_bytes": 1024,
        "migrate_on_start": False,
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def signed_headers(body: bytes, *, secret: str = SECRET, ts: int | None = None) -> dict[str, str]:
    stamp = int(time.time()) if ts is None else ts
    return {TIMESTAMP_HEADER: str(stamp), SIGNATURE_HEADER: sign(secret, stamp, body)}


def make_email(*attachments: tuple[bytes, str, str]) -> bytes:
    msg = EmailMessage()
    msg["From"] = "fax-gateway@example.test"
    msg["To"] = "intake@example.test"
    msg["Subject"] = "Synthetic referral"
    msg.set_content("See attached.")
    for data, maintype, subtype in attachments:
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename="fax.bin")
    return msg.as_bytes()


# ------------------------------------------------------------------ unit (no database)


def test_webhook_rejects_bad_signature_with_reason_only() -> None:
    client = TestClient(create_app(settings()))
    response = client.post(
        "/v1/webhooks/fax", content=PDF, headers=signed_headers(PDF, secret="wrong")
    )
    assert response.status_code == 401
    assert response.json() == {"detail": {"reason": "bad_signature"}}


def test_webhook_rejects_replayed_request() -> None:
    client = TestClient(create_app(settings()))
    old = int(time.time()) - 3600
    response = client.post("/v1/webhooks/fax", content=PDF, headers=signed_headers(PDF, ts=old))
    assert response.status_code == 401
    assert response.json()["detail"]["reason"] == "expired"


def test_webhook_fails_closed_without_secrets() -> None:
    client = TestClient(create_app(settings(webhook_secrets=SecretStr(""))))
    response = client.post("/v1/webhooks/fax", content=PDF, headers=signed_headers(PDF))
    assert response.status_code == 401
    assert response.json()["detail"]["reason"] == "no_secret_configured"


def test_oversized_body_is_rejected_before_signature_check() -> None:
    client = TestClient(create_app(settings()))
    response = client.post("/v1/webhooks/fax", content=b"%PDF-" + b"x" * 2000)
    assert response.status_code == 413


def test_valid_webhook_without_storage_is_503() -> None:
    client = TestClient(create_app(settings()))
    response = client.post("/v1/webhooks/fax", content=PDF, headers=signed_headers(PDF))
    assert response.status_code == 503


def test_upload_needs_a_token() -> None:
    client = TestClient(create_app(settings(), token_verifier=verifier()))
    response = client.post("/v1/documents", content=PDF)
    assert response.status_code == 401
    assert response.json() == {"detail": {"reason": "missing_token"}}


def test_upload_closed_when_auth_not_configured() -> None:
    client = TestClient(create_app(settings()))
    response = client.post("/v1/documents", content=PDF, headers=bearer(mint()))
    assert response.status_code == 503


def test_email_attachment_extraction_uses_magic_bytes() -> None:
    raw = make_email(
        (PDF, "application", "octet-stream"),  # wrong declared type, still a PDF
        (b"not a fax", "application", "pdf"),  # declared PDF, is not
        (TIFF, "image", "tiff"),
    )
    assert extract_email_attachments(raw) == [PDF, TIFF]
    assert extract_email_attachments(make_email()) == []


# ------------------------------------------------------------------ integration


@pytest.fixture
def client(session_factory: sessionmaker[Session]) -> tuple[TestClient, InMemoryObjectStore]:
    store = InMemoryObjectStore()
    with session_scope(session_factory) as session:
        grant_role(session, "pract-coord", Role.COORDINATOR, actor="test")
    app = create_app(
        settings(), session_factory=session_factory, store=store, token_verifier=verifier()
    )
    return TestClient(app, headers=bearer(mint("pract-coord"))), store


def count(factory: sessionmaker[Session], model: type) -> int:
    with session_scope(factory) as session:
        return int(session.execute(select(func.count()).select_from(model)).scalar_one())


@pytest.mark.integration
def test_fax_webhook_creates_document_job_and_audit(
    client: tuple[TestClient, InMemoryObjectStore], session_factory: sessionmaker[Session]
) -> None:
    http, store = client
    response = http.post("/v1/webhooks/fax", content=PDF, headers=signed_headers(PDF))
    assert response.status_code == 202
    body = response.json()
    assert body["duplicate"] is False

    with session_scope(session_factory) as session:
        doc = session.execute(select(InboundDocument)).scalar_one()
        assert str(doc.id) == body["document_id"]
        assert (doc.state, doc.source, doc.content_type) == (
            "RECEIVED",
            "webhook",
            "application/pdf",
        )
        assert store.get(key=doc.storage_key) == PDF
        job = session.execute(select(Job)).scalar_one()
        assert (job.stage, job.state) == ("prepare", "queued")
        event = session.execute(
            select(AuditEvent).where(AuditEvent.action == "document.received")
        ).scalar_one()
        assert event.action == "document.received"
        assert event.detail == {"source": "webhook", "to_state": "RECEIVED"}
        assert verify_chain(session).ok


@pytest.mark.integration
def test_same_file_twice_creates_one_document(
    client: tuple[TestClient, InMemoryObjectStore], session_factory: sessionmaker[Session]
) -> None:
    http, store = client
    first = http.post("/v1/webhooks/fax", content=PDF, headers=signed_headers(PDF))
    second = http.post("/v1/documents", content=PDF)
    assert (first.status_code, second.status_code) == (202, 200)
    assert second.json()["duplicate"] is True
    assert second.json()["document_id"] == first.json()["document_id"]
    assert count(session_factory, InboundDocument) == 1
    assert count(session_factory, Job) == 1
    assert store.put_count == 1


@pytest.mark.integration
def test_concurrent_identical_uploads_create_one_document(
    client: tuple[TestClient, InMemoryObjectStore], session_factory: sessionmaker[Session]
) -> None:
    http, _store = client
    statuses: list[int] = []
    lock = threading.Lock()

    def send() -> None:
        status = http.post("/v1/documents", content=TIFF).status_code
        with lock:
            statuses.append(status)

    threads = [threading.Thread(target=send) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(statuses).count(202) == 1
    assert sorted(statuses).count(200) == 7
    assert count(session_factory, InboundDocument) == 1
    assert count(session_factory, Job) == 1


@pytest.mark.integration
@pytest.mark.parametrize(
    ("body", "status", "reason"),
    [
        (b"", 400, "empty"),
        (b"<html>not a fax</html>", 415, "unsupported_type"),
    ],
)
def test_upload_rejections(
    client: tuple[TestClient, InMemoryObjectStore],
    session_factory: sessionmaker[Session],
    body: bytes,
    status: int,
    reason: str,
) -> None:
    http, _ = client
    response = http.post("/v1/documents", content=body)
    assert response.status_code == status
    assert response.json() == {"detail": {"reason": reason}}
    assert count(session_factory, InboundDocument) == 0


@pytest.mark.integration
def test_email_webhook_ingests_each_attachment(
    client: tuple[TestClient, InMemoryObjectStore], session_factory: sessionmaker[Session]
) -> None:
    http, _ = client
    raw = make_email((PDF, "application", "pdf"), (TIFF, "image", "tiff"))
    response = http.post("/v1/webhooks/email", content=raw, headers=signed_headers(raw))
    assert response.status_code == 202
    assert len(response.json()["documents"]) == 2
    with session_scope(session_factory) as session:
        sources = set(session.execute(select(InboundDocument.source)).scalars())
    assert sources == {"email"}

    empty = make_email()
    response = http.post("/v1/webhooks/email", content=empty, headers=signed_headers(empty))
    assert response.status_code == 422


@pytest.mark.integration
def test_readyz_checks_database_and_storage(
    client: tuple[TestClient, InMemoryObjectStore],
) -> None:
    http, _ = client
    body = http.get("/readyz").json()
    assert body["status"] == "ok"
    assert body["checks"] == {"database": "ok", "storage": "ok"}
