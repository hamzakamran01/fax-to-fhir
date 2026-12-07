"""Shared fixtures for worker tests: the review API and outbox relay over one database."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.auth import StaticKeySource, TokenVerifier
from faxfhir_api.main import create_app
from faxfhir_api.settings import Settings
from faxfhir_core.rbac import Role
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.flags import WRITES_PAUSED, set_flag
from faxfhir_platform.staff import grant_role
from faxfhir_platform.storage import InMemoryObjectStore
from faxfhir_worker.relay import WriteRelay

from .fhir_fakes import ConditionalFHIR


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
