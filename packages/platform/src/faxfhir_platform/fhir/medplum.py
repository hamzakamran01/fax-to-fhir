"""Medplum FHIR R4 adapter (OAuth2 client credentials).

Implements :class:`faxfhir_core.providers.FHIRAdapter` on top of
:class:`faxfhir_platform.fhir.http.FHIRHttpClient`: ``search`` for patient
matching and ``transact`` for the approval write (one conditional transaction
bundle). Nothing is created outside a transaction: Medplum cannot search Binary,
so a Binary upload could not be made exactly-once (ADR 0015).

The access token is cached until shortly before expiry and refreshed once on 401.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar

import httpx

from faxfhir_platform.fhir.http import (
    FHIRAuthError,
    FHIRError,
    FHIRHttpClient,
    FHIRUnavailableError,
    SearchPage,
    raise_for_status,
)

__all__ = [
    "FHIRAuthError",
    "FHIRError",
    "FHIRUnavailableError",
    "MedplumClient",
    "MedplumSettings",
    "SearchPage",
    "build_medplum_client",
]

TOKEN_REFRESH_MARGIN_SECONDS = 60.0
FHIR_PATH = "fhir/R4/"


@dataclass(frozen=True, slots=True)
class MedplumSettings:
    base_url: str
    """Server root, for example ``http://medplum-server:8103/``."""
    client_id: str
    client_secret: str
    timeout_seconds: float = 10.0


class MedplumClient(FHIRHttpClient):
    """Thread-safe Medplum adapter. Reuses one HTTP connection pool."""

    name = "medplum"
    fhir_path: ClassVar[str] = FHIR_PATH
    hosts_staff_identity: ClassVar[bool] = True
    """Medplum is the staff identity provider (ADR 0012)."""

    def __init__(
        self,
        settings: MedplumSettings,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Any = time.monotonic,
    ) -> None:
        super().__init__(
            settings.base_url, timeout_seconds=settings.timeout_seconds, transport=transport
        )
        self._settings = settings
        self._clock = clock
        self._lock = threading.Lock()
        self._token: str | None = None
        self._token_expires_at = 0.0

    # ------------------------------------------------------------------ auth

    def _fetch_token(self) -> str:
        try:
            response = self._http.post(
                "oauth2/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self._settings.client_id,
                    "client_secret": self._settings.client_secret,
                },
                headers={"Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise FHIRUnavailableError(type(exc).__name__) from None
        if response.status_code in (400, 401, 403):
            raise FHIRAuthError(f"token request refused: {response.status_code}")
        raise_for_status(response)
        body = response.json()
        self._token = str(body["access_token"])
        lifetime = float(body.get("expires_in", 3600))
        self._token_expires_at = self._clock() + lifetime - TOKEN_REFRESH_MARGIN_SECONDS
        return self._token

    def _bearer(self, *, refresh: bool = False) -> str:
        with self._lock:
            if refresh or self._token is None or self._clock() >= self._token_expires_at:
                return self._fetch_token()
            return self._token

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        content: bytes | None = None,
        json_body: Any = None,
        content_type: str | None = None,
    ) -> httpx.Response:
        for attempt in (1, 2):
            token = self._bearer(refresh=attempt == 2)
            headers = {"Authorization": f"Bearer {token}"}
            if content_type:
                headers["Content-Type"] = content_type
            response = self._send(
                method, path, headers=headers, params=params, content=content, json_body=json_body
            )
            if response.status_code != 401:
                return response
        raise FHIRAuthError("access token rejected after refresh")


def build_medplum_client(env: Mapping[str, str]) -> MedplumClient | None:
    """Client from ``FAXFHIR_MEDPLUM_*`` settings, or None when no client is configured."""
    client_id = env.get("FAXFHIR_MEDPLUM_CLIENT_ID", "")
    client_secret = env.get("FAXFHIR_MEDPLUM_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        return None
    return MedplumClient(
        MedplumSettings(
            base_url=env.get("FAXFHIR_MEDPLUM_BASE_URL", "http://localhost:8103/"),
            client_id=client_id,
            client_secret=client_secret,
            timeout_seconds=float(env.get("FAXFHIR_MEDPLUM_TIMEOUT_SECONDS", "10")),
        )
    )
