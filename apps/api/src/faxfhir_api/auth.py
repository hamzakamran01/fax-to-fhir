"""Staff authentication and authorization (task 3.1, ADR 0012).

Identity: Medplum issues short-lived access tokens (ES384 JWTs) to staff who sign
in through the web app with OAuth PKCE. The API verifies the signature against
Medplum's JWKS, the issuer, the expiry, and that the token was issued to the web
client (``client_id``) for a ``Practitioner`` profile. Service tokens (a
``ClientApplication`` profile) are not staff and are refused.

Authorization: the practitioner's role is read from ``staff_roles`` on every
request (no caching, so a revocation takes effect at once) and checked against
the permission the route needs (:mod:`faxfhir_core.rbac`).

Failures return 401 or 403 with a reason code only; token contents are never
logged or echoed.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import jwt
from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_core.rbac import Permission, Role, has_permission
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.staff import InvalidPractitionerIdError, role_of

log = logging.getLogger("faxfhir.api.auth")

ALGORITHMS = ("ES384", "ES256", "RS256")
LEEWAY_SECONDS = 30
PRACTITIONER_PREFIX = "Practitioner/"


class AuthReason(StrEnum):
    MISSING = "missing_token"
    MALFORMED = "malformed_token"
    INVALID = "invalid_token"
    EXPIRED = "expired_token"
    WRONG_CLIENT = "wrong_client"
    NOT_STAFF = "not_staff"
    NO_ROLE = "no_role"
    FORBIDDEN = "forbidden"
    UNAVAILABLE = "auth_unavailable"


class AuthError(Exception):
    def __init__(self, reason: AuthReason) -> None:
        super().__init__(reason.value)
        self.reason = reason

    @property
    def status(self) -> int:
        if self.reason is AuthReason.UNAVAILABLE:
            return 503
        if self.reason in (AuthReason.NO_ROLE, AuthReason.FORBIDDEN):
            return 403
        return 401


@dataclass(frozen=True, slots=True)
class Principal:
    """An authenticated staff member. ``actor`` is the audit and Provenance identity."""

    practitioner_id: str
    role: Role
    login_id: str

    @property
    def actor(self) -> str:
        return f"{PRACTITIONER_PREFIX}{self.practitioner_id}"

    def can(self, permission: Permission) -> bool:
        return has_permission(self.role, permission)


class KeySource:
    """Signing keys by ``kid``. The JWKS implementation refetches on an unknown kid."""

    def key_for(self, kid: str) -> Any:  # pragma: no cover - interface
        raise NotImplementedError


class JWKSKeySource(KeySource):
    """Medplum's JWKS, cached; refetched at most every ``min_refresh_seconds`` on a miss."""

    def __init__(self, jwks_url: str, *, timeout: float = 5.0, min_refresh_seconds: float = 60.0):
        self._client = jwt.PyJWKClient(jwks_url, cache_keys=False, timeout=int(timeout))
        self._keys: dict[str, Any] = {}
        self._fetched_at = float("-inf")
        self._min_refresh = min_refresh_seconds
        self._lock = threading.Lock()

    def key_for(self, kid: str) -> Any:
        key = self._keys.get(kid)
        if key is not None:
            return key
        with self._lock:
            if kid not in self._keys and time.monotonic() - self._fetched_at >= self._min_refresh:
                try:
                    fetched = self._client.get_signing_keys(refresh=True)
                except jwt.PyJWKClientError as exc:
                    log.warning("jwks fetch failed", extra={"reason_code": type(exc).__name__})
                    raise AuthError(AuthReason.UNAVAILABLE) from None
                self._fetched_at = time.monotonic()
                self._keys = {k.key_id: k.key for k in fetched if k.key_id}
        key = self._keys.get(kid)
        if key is None:
            raise AuthError(AuthReason.INVALID)
        return key


class StaticKeySource(KeySource):
    """Fixed keys, for tests."""

    def __init__(self, keys: dict[str, Any]) -> None:
        self._keys = dict(keys)

    def key_for(self, kid: str) -> Any:
        try:
            return self._keys[kid]
        except KeyError:
            raise AuthError(AuthReason.INVALID) from None


@dataclass(frozen=True, slots=True)
class TokenClaims:
    practitioner_id: str
    login_id: str


class TokenVerifier:
    def __init__(self, keys: KeySource, *, issuer: str, client_ids: frozenset[str]) -> None:
        if not client_ids:
            raise ValueError("at least one allowed client id is required")
        self._keys = keys
        self._issuer = issuer
        self._client_ids = client_ids

    def verify(self, token: str) -> TokenClaims:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError:
            raise AuthError(AuthReason.MALFORMED) from None
        kid = header.get("kid")
        if not isinstance(kid, str) or header.get("alg") not in ALGORITHMS:
            raise AuthError(AuthReason.MALFORMED)
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                self._keys.key_for(kid),
                algorithms=list(ALGORITHMS),
                issuer=self._issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": ["exp", "iat", "iss", "sub"], "verify_aud": False},
            )
        except jwt.ExpiredSignatureError:
            raise AuthError(AuthReason.EXPIRED) from None
        except jwt.InvalidTokenError:
            raise AuthError(AuthReason.INVALID) from None
        if claims.get("client_id") not in self._client_ids:
            raise AuthError(AuthReason.WRONG_CLIENT)
        profile = claims.get("profile")
        if not isinstance(profile, str) or not profile.startswith(PRACTITIONER_PREFIX):
            raise AuthError(AuthReason.NOT_STAFF)
        return TokenClaims(
            practitioner_id=profile.removeprefix(PRACTITIONER_PREFIX),
            login_id=str(claims.get("login_id", "")),
        )


def bearer_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthError(AuthReason.MISSING)
    return token.strip()


def authenticate(
    token: str, verifier: TokenVerifier, session_factory: sessionmaker[Session]
) -> Principal:
    claims = verifier.verify(token)
    try:
        with session_scope(session_factory) as session:
            role = role_of(session, claims.practitioner_id)
    except InvalidPractitionerIdError:
        raise AuthError(AuthReason.NOT_STAFF) from None
    if role is None:
        raise AuthError(AuthReason.NO_ROLE)
    return Principal(practitioner_id=claims.practitioner_id, role=role, login_id=claims.login_id)


def require(permission: Permission | None) -> Callable[[Request], Any]:
    """FastAPI dependency: the authenticated principal, if it holds ``permission``.

    ``None`` accepts any staff member with a role (for example ``GET /v1/me``).
    """

    async def dependency(request: Request) -> Principal:
        verifier: TokenVerifier | None = request.app.state.token_verifier
        factory: sessionmaker[Session] | None = request.app.state.session_factory
        try:
            token = bearer_token(request)
            if verifier is None or factory is None:
                raise AuthError(AuthReason.UNAVAILABLE)
            principal = await run_in_threadpool(authenticate, token, verifier, factory)
            if permission is not None and not principal.can(permission):
                raise AuthError(AuthReason.FORBIDDEN)
        except AuthError as exc:
            log.info("request refused", extra={"reason_code": exc.reason.value})
            headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
            raise HTTPException(
                status_code=exc.status, detail={"reason": exc.reason.value}, headers=headers
            ) from None
        request.state.principal = principal
        return principal

    return dependency
