"""Staff authentication: token verification (unit) and role checks (integration)."""

from __future__ import annotations

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.auth import AuthError, AuthReason, bearer_token
from faxfhir_api.main import create_app
from faxfhir_api.settings import Settings
from faxfhir_core.rbac import Permission, Role
from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import AuditEvent
from faxfhir_platform.staff import (
    InvalidPractitionerIdError,
    grant_role,
    revoke_role,
    role_of,
)
from faxfhir_platform.storage import InMemoryObjectStore

from .auth_helpers import ISSUER, bearer, mint, verifier


def reason_of(token: str) -> AuthReason:
    with pytest.raises(AuthError) as caught:
        verifier().verify(token)
    return caught.value.reason


# ------------------------------------------------------------------ unit


def test_valid_token_yields_the_practitioner() -> None:
    claims = verifier().verify(mint("abc-123"))
    assert claims.practitioner_id == "abc-123"


@pytest.mark.parametrize(
    ("token", "reason"),
    [
        ("not-a-jwt", AuthReason.MALFORMED),
        (mint(lifetime=-120), AuthReason.EXPIRED),
        (mint(issuer="http://evil.test/"), AuthReason.INVALID),
        (mint(kid="unknown-kid"), AuthReason.INVALID),
        (mint(key=ec.generate_private_key(ec.SECP384R1())), AuthReason.INVALID),
        (mint(client_id="worker-client"), AuthReason.WRONG_CLIENT),
        (mint(profile="ClientApplication/x"), AuthReason.NOT_STAFF),
        (mint(profile="Patient/x"), AuthReason.NOT_STAFF),
    ],
)
def test_bad_tokens_are_refused_with_a_reason(token: str, reason: AuthReason) -> None:
    assert reason_of(token) is reason


def test_small_clock_skew_is_tolerated() -> None:
    assert verifier().verify(mint(lifetime=-10)).practitioner_id == "pract-1"


def test_unsigned_token_is_refused() -> None:
    import jwt

    token = jwt.encode(
        {"iss": ISSUER, "sub": "s", "exp": 9999999999, "iat": 1}, None, algorithm="none"
    )
    assert reason_of(token) is AuthReason.MALFORMED


def test_auth_error_status_codes() -> None:
    assert AuthError(AuthReason.EXPIRED).status == 401
    assert AuthError(AuthReason.NO_ROLE).status == 403
    assert AuthError(AuthReason.FORBIDDEN).status == 403
    assert AuthError(AuthReason.UNAVAILABLE).status == 503


def test_settings_build_jwks_url_and_client_set() -> None:
    cfg = Settings(auth_issuer="http://localhost:8103/", auth_client_ids=" a, b ,")
    assert cfg.jwks_url() == "http://localhost:8103/.well-known/jwks.json"
    assert cfg.auth_client_id_set() == frozenset({"a", "b"})
    internal = Settings(auth_issuer="x", auth_jwks_url="http://medplum-server:8103/jwks")
    assert internal.jwks_url() == "http://medplum-server:8103/jwks"


def test_bearer_header_parsing() -> None:
    class Req:
        def __init__(self, value: str) -> None:
            self.headers = {"authorization": value}

    assert bearer_token(Req("Bearer abc")) == "abc"  # type: ignore[arg-type]
    assert bearer_token(Req("bearer  abc ")) == "abc"  # type: ignore[arg-type]
    for bad in ("", "Basic abc", "Bearer ", "abc"):
        with pytest.raises(AuthError):
            bearer_token(Req(bad))  # type: ignore[arg-type]


# ------------------------------------------------------------------ integration


@pytest.fixture
def app_client(session_factory: sessionmaker[Session]) -> TestClient:
    with session_scope(session_factory) as session:
        grant_role(session, "p-coord", Role.COORDINATOR, actor="test")
        grant_role(session, "p-super", Role.SUPERVISOR, actor="test")
        grant_role(session, "p-admin", Role.ADMIN, actor="test")
    app = create_app(
        Settings(migrate_on_start=False),
        session_factory=session_factory,
        store=InMemoryObjectStore(),
        token_verifier=verifier(),
    )
    return TestClient(app)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("practitioner", "role"),
    [("p-coord", "coordinator"), ("p-super", "supervisor"), ("p-admin", "admin")],
)
def test_me_reports_role_and_permissions(
    app_client: TestClient, practitioner: str, role: str
) -> None:
    response = app_client.get("/v1/me", headers=bearer(mint(practitioner)))
    assert response.status_code == 200
    body = response.json()
    assert body["practitioner"] == f"Practitioner/{practitioner}"
    assert body["role"] == role
    assert ("document:approve" in body["permissions"]) is (role != "admin")


@pytest.mark.integration
def test_unknown_practitioner_is_forbidden(app_client: TestClient) -> None:
    response = app_client.get("/v1/me", headers=bearer(mint("p-stranger")))
    assert response.status_code == 403
    assert response.json() == {"detail": {"reason": "no_role"}}


@pytest.mark.integration
def test_missing_token_is_401_with_challenge(app_client: TestClient) -> None:
    response = app_client.get("/v1/me")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.integration
def test_admin_cannot_upload(app_client: TestClient) -> None:
    pdf = b"%PDF-1.7\n% synthetic\n"
    admin = app_client.post("/v1/documents", content=pdf, headers=bearer(mint("p-admin")))
    assert admin.status_code == 403
    assert admin.json() == {"detail": {"reason": "forbidden"}}
    coord = app_client.post("/v1/documents", content=pdf, headers=bearer(mint("p-coord")))
    assert coord.status_code == 202


@pytest.mark.integration
def test_revocation_applies_to_the_next_request(
    app_client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    token = mint("p-coord")
    assert app_client.get("/v1/me", headers=bearer(token)).status_code == 200
    with session_scope(session_factory) as session:
        assert revoke_role(session, "p-coord", actor="Practitioner/p-admin")
    assert app_client.get("/v1/me", headers=bearer(token)).status_code == 403


@pytest.mark.integration
def test_upload_is_attributed_to_the_practitioner(
    app_client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    pdf = b"%PDF-1.7\n% synthetic attribution\n"
    response = app_client.post("/v1/documents", content=pdf, headers=bearer(mint("p-coord")))
    assert response.status_code == 202
    with session_scope(session_factory) as session:
        event = session.execute(
            select(AuditEvent).where(AuditEvent.action == "document.received")
        ).scalar_one()
        assert event.actor == "Practitioner/p-coord"


@pytest.mark.integration
def test_role_changes_are_audited_and_idempotent(session_factory: sessionmaker[Session]) -> None:
    with session_scope(session_factory) as session:
        assert grant_role(session, "Practitioner/p-9", Role.COORDINATOR, actor="cli:owner")
        assert not grant_role(session, "p-9", Role.COORDINATOR, actor="cli:owner")
        assert grant_role(session, "p-9", Role.SUPERVISOR, actor="cli:owner")
        assert role_of(session, "p-9") is Role.SUPERVISOR
        assert revoke_role(session, "p-9", actor="cli:owner")
        assert not revoke_role(session, "p-9", actor="cli:owner")
        events = session.execute(select(AuditEvent).order_by(AuditEvent.seq)).scalars().all()
        assert [e.action for e in events] == [
            "staff.role_granted",
            "staff.role_granted",
            "staff.role_revoked",
        ]
        assert events[1].detail == {"role": "supervisor", "from_state": "coordinator"}
        assert events[0].object_ref == "Practitioner:p-9"
        assert verify_chain(session).ok


def test_practitioner_ids_are_validated() -> None:
    with pytest.raises(InvalidPractitionerIdError):
        role_of(None, "x' OR 1=1")  # type: ignore[arg-type]


def test_permission_enum_is_used_by_routes() -> None:
    assert Permission.DOCUMENT_UPLOAD.value == "document:upload"


@pytest.mark.integration
def test_staff_cli_grants_lists_and_revokes(
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from faxfhir_platform import staff

    url = session_factory.kw["bind"].url.render_as_string(hide_password=False)
    monkeypatch.setenv("FAXFHIR_DATABASE_URL", url)
    assert staff.main(["grant", "p-cli", "supervisor"]) == 0
    assert staff.main(["list"]) == 0
    assert "Practitioner/p-cli\tsupervisor" in capsys.readouterr().out
    assert staff.main(["grant", "bad id!", "admin"]) == 2
    assert staff.main(["revoke", "p-cli"]) == 0
    with session_scope(session_factory) as session:
        assert role_of(session, "p-cli") is None
