"""Test identity provider: an ES384 key pair that signs Medplum-shaped access tokens."""

from __future__ import annotations

import time
import uuid
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import ec

from faxfhir_api.auth import StaticKeySource, TokenVerifier

ISSUER = "http://medplum.test/"
WEB_CLIENT = "web-client-id"
KID = "test-key-1"

_KEY = ec.generate_private_key(ec.SECP384R1())


def verifier() -> TokenVerifier:
    return TokenVerifier(
        StaticKeySource({KID: _KEY.public_key()}), issuer=ISSUER, client_ids=frozenset({WEB_CLIENT})
    )


def mint(
    practitioner_id: str = "pract-1",
    *,
    profile: str | None = None,
    client_id: str = WEB_CLIENT,
    issuer: str = ISSUER,
    lifetime: int = 900,
    kid: str = KID,
    key: Any = None,
    **extra: Any,
) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": issuer,
        "aud": issuer,
        "sub": str(uuid.uuid4()),
        "client_id": client_id,
        "login_id": str(uuid.uuid4()),
        "profile": profile if profile is not None else f"Practitioner/{practitioner_id}",
        "scope": "openid offline",
        "iat": now,
        "nbf": now,
        "exp": now + lifetime,
        **extra,
    }
    return jwt.encode(claims, key or _KEY, algorithm="ES384", headers={"kid": kid})


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
