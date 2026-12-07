"""Medplum FHIR R4 adapter (OAuth2 client credentials).

Implements :class:`faxfhir_core.providers.FHIRAdapter`: ``search`` for patient
matching and ``transact`` for the approval write (one conditional transaction
bundle). Nothing is created outside a transaction: Medplum cannot search Binary,
so a Binary upload could not be made exactly-once (ADR 0015).

Safety:

* Search parameters can hold PHI (a name prefix, a birth date). They are sent
  only to the configured FHIR server and never logged: logs carry the resource
  type, status code, result count and duration.
* Requests time out; 429 and 5xx answers raise :class:`FHIRUnavailableError` so the
  job queue retries with backoff instead of the stage recording a false "new patient".
* The access token is cached until shortly before expiry and refreshed once on 401.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import httpx
from opentelemetry.trace import StatusCode

from faxfhir_core.fhir_bundle import parse_transaction_response
from faxfhir_core.providers import FHIRWriteResult
from faxfhir_platform.telemetry import tracer

log = logging.getLogger("faxfhir.fhir.medplum")

TOKEN_REFRESH_MARGIN_SECONDS = 60.0
FHIR_PATH = "fhir/R4/"


class FHIRError(RuntimeError):
    """The FHIR server refused a request (4xx other than 401 and 429). Not retryable as is."""


class FHIRUnavailableError(FHIRError):
    """Transport error, timeout, 429 or 5xx. The caller should retry later."""


class FHIRAuthError(FHIRError):
    """Client credentials were rejected."""


@dataclass(frozen=True, slots=True)
class MedplumSettings:
    base_url: str
    """Server root, for example ``http://medplum-server:8103/``."""
    client_id: str
    client_secret: str
    timeout_seconds: float = 10.0


@dataclass(frozen=True, slots=True)
class SearchPage:
    resources: tuple[dict[str, Any], ...]
    has_next: bool


class MedplumClient:
    """Thread-safe Medplum adapter. Reuses one HTTP connection pool."""

    name = "medplum"

    def __init__(
        self,
        settings: MedplumSettings,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Any = time.monotonic,
    ) -> None:
        base = settings.base_url if settings.base_url.endswith("/") else settings.base_url + "/"
        self._settings = settings
        self._clock = clock
        self._http = httpx.Client(
            base_url=base,
            timeout=settings.timeout_seconds,
            transport=transport,
            headers={"Accept": "application/fhir+json"},
        )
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
        _raise_for_status(response)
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
            try:
                response = self._http.request(
                    method, path, params=params, content=content, json=json_body, headers=headers
                )
            except httpx.HTTPError as exc:
                raise FHIRUnavailableError(type(exc).__name__) from None
            if response.status_code != 401:
                return response
        raise FHIRAuthError("access token rejected after refresh")

    def _get(self, path: str, params: Mapping[str, str]) -> httpx.Response:
        return self._request("GET", path, params=params)

    # ------------------------------------------------------------------ FHIRAdapter

    def search_page(self, resource_type: str, params: Mapping[str, str]) -> SearchPage:
        """One page of a search, with every entry (matches and includes)."""
        started = time.perf_counter()
        # Search parameters can hold PHI: the span names the resource type only.
        with tracer().start_as_current_span(
            "fhir.search", attributes={"faxfhir.resource_type": resource_type}
        ) as span:
            response = self._get(FHIR_PATH + resource_type, params)
            span.set_attribute("http.response.status_code", response.status_code)
            if response.status_code >= 400:
                span.set_status(StatusCode.ERROR)
        _raise_for_status(response)
        bundle = response.json()
        resources = tuple(
            entry["resource"] for entry in bundle.get("entry") or () if "resource" in entry
        )
        has_next = any(link.get("relation") == "next" for link in bundle.get("link") or ())
        log.info(
            "fhir search",
            extra={
                "resource_type": resource_type,
                "status_code": response.status_code,
                "count": len(resources),
                "duration_ms": round((time.perf_counter() - started) * 1000),
            },
        )
        return SearchPage(resources=resources, has_next=has_next)

    def search(self, resource_type: str, params: Mapping[str, str]) -> Sequence[dict[str, Any]]:
        return self.search_page(resource_type, params).resources

    def transact(self, *, bundle: dict[str, Any], idempotency_key: str) -> FHIRWriteResult:
        """POST a transaction bundle. Every entry is conditional, so a replay is safe.

        429, 5xx and transport errors raise :class:`FHIRUnavailableError` (retry);
        other 4xx raise :class:`FHIRError` (the bundle itself is wrong: do not retry).
        Medplum can answer 200 with an error status on every entry (its rate limiter
        does: each entry is 429); entry statuses are classified the same way.
        Only the status code and counts are logged, never the OperationOutcome.
        """
        started = time.perf_counter()
        with tracer().start_as_current_span(
            "fhir.transaction", attributes={"faxfhir.idempotency_key": idempotency_key}
        ) as span:
            response = self._request(
                "POST",
                FHIR_PATH.rstrip("/"),
                json_body=bundle,
                content_type="application/fhir+json",
            )
            span.set_attribute("http.response.status_code", response.status_code)
            span.set_attribute("faxfhir.count", len(bundle.get("entry") or ()))
            if response.status_code >= 400:
                span.set_status(StatusCode.ERROR)
        _raise_for_status(response)
        body = response.json()
        _raise_for_entry_status(body)
        outcome = parse_transaction_response(bundle, body)
        log.info(
            "fhir transaction",
            extra={
                "status_code": response.status_code,
                "count": len(outcome.resource_ids),
                "created_count": outcome.created,
                "duration_ms": round((time.perf_counter() - started) * 1000),
            },
        )
        return FHIRWriteResult(
            idempotency_key=idempotency_key,
            resource_ids=outcome.resource_ids,
            created=outcome.created > 0,
            created_count=outcome.created,
            existing_count=outcome.existing,
        )

    def close(self) -> None:
        self._http.close()


def _raise_for_status(response: httpx.Response) -> None:
    status = response.status_code
    if status == 429 or status >= 500:
        raise FHIRUnavailableError(f"FHIR server returned {status}")
    if status >= 400:
        # The OperationOutcome can echo search values, so only the status is kept.
        raise FHIRError(f"FHIR server returned {status}")


def _raise_for_entry_status(body: Mapping[str, Any]) -> None:
    """A 200 transaction response whose entries failed: retry on 429 and 5xx, else refuse."""
    codes = []
    for entry in body.get("entry") or ():
        status = str((entry.get("response") or {}).get("status", ""))
        if status[:3].isdigit():
            codes.append(int(status[:3]))
    failed = [code for code in codes if code >= 400]
    if not failed:
        return
    if any(code == 429 or code >= 500 for code in failed):
        raise FHIRUnavailableError(f"FHIR transaction entries returned {max(failed)}")
    raise FHIRError(f"FHIR transaction entries returned {max(failed)}")


def build_fhir_adapter(env: Mapping[str, str]) -> MedplumClient | None:
    """Adapter from ``FAXFHIR_MEDPLUM_*`` settings, or None when no client is configured."""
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
