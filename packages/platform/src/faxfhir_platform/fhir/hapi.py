"""HAPI FHIR R4 adapter: the second write target (PLAN 5.1, ADR 0020).

HAPI's JPA server has no built-in login; deployments put it behind a gateway that
checks a bearer token, or run it on a private network. This adapter sends a
static bearer token when one is configured and nothing otherwise.

Everything else (search, conditional transactions, error classification, logging
without PHI) comes from :class:`faxfhir_platform.fhir.http.FHIRHttpClient`, so the
write contract is identical to Medplum's: every entry is a conditional create, a
replayed bundle creates nothing, Provenance is tagged with the approval key.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar

import httpx

from faxfhir_platform.fhir.http import FHIRAuthError, FHIRHttpClient


@dataclass(frozen=True, slots=True)
class HapiSettings:
    base_url: str
    """FHIR base, for example ``http://hapi:8080/fhir/``."""
    bearer_token: str = field(default="", repr=False)
    timeout_seconds: float = 10.0


class HapiClient(FHIRHttpClient):
    """HAPI FHIR JPA server adapter."""

    name: ClassVar[str] = "hapi"
    fhir_path: ClassVar[str] = ""

    def __init__(
        self, settings: HapiSettings, *, transport: httpx.BaseTransport | None = None
    ) -> None:
        super().__init__(
            settings.base_url, timeout_seconds=settings.timeout_seconds, transport=transport
        )
        self._authorization = f"Bearer {settings.bearer_token}" if settings.bearer_token else ""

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
        headers: dict[str, str] = {}
        if self._authorization:
            headers["Authorization"] = self._authorization
        if content_type:
            headers["Content-Type"] = content_type
        response = self._send(
            method, path, headers=headers, params=params, content=content, json_body=json_body
        )
        if response.status_code in (401, 403):
            raise FHIRAuthError(f"FHIR server refused credentials: {response.status_code}")
        return response


def build_hapi_client(env: Mapping[str, str]) -> HapiClient | None:
    """Client from ``FAXFHIR_HAPI_*`` settings, or None when no base URL is configured."""
    base_url = env.get("FAXFHIR_HAPI_BASE_URL", "")
    if not base_url:
        return None
    return HapiClient(
        HapiSettings(
            base_url=base_url,
            bearer_token=env.get("FAXFHIR_HAPI_BEARER_TOKEN", ""),
            timeout_seconds=float(env.get("FAXFHIR_HAPI_TIMEOUT_SECONDS", "10")),
        )
    )
