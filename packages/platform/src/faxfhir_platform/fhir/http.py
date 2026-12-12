"""Shared FHIR R4 REST client: search and conditional transactions over httpx.

Server adapters (:mod:`.medplum`, :mod:`.hapi`) subclass :class:`FHIRHttpClient`
and only add how a request is authorized and where the FHIR base lives. Search,
transaction, error classification, logging and tracing are the same for every
server, so the write contract (ADR 0007, ADR 0015) is enforced in one place.

Safety:

* Search parameters can hold PHI (a name prefix, a birth date). They are sent
  only to the configured FHIR server and never logged: logs carry the resource
  type, status code, result count and duration.
* 409, 429, 5xx and transport errors raise :class:`FHIRUnavailableError` (retry
  later); other 4xx raise :class:`FHIRError` (the request itself is wrong). 409 is
  a concurrency conflict: HAPI answers it to the loser of two overlapping
  conditional creates (its unique match-URL index), and a retry is a safe replay. An
  OperationOutcome can echo submitted values, so only status codes are kept.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar

import httpx
from opentelemetry.trace import StatusCode

from faxfhir_core.fhir_bundle import parse_transaction_response
from faxfhir_core.providers import FHIRWriteResult
from faxfhir_platform.telemetry import tracer


class FHIRError(RuntimeError):
    """The FHIR server refused a request (4xx other than 401 and 429). Not retryable as is."""


class FHIRUnavailableError(FHIRError):
    """Transport error, timeout, 409 conflict, 429 or 5xx. The caller should retry later."""


class FHIRAuthError(FHIRError):
    """Client credentials were rejected."""


@dataclass(frozen=True, slots=True)
class SearchPage:
    resources: tuple[dict[str, Any], ...]
    has_next: bool


class FHIRHttpClient:
    """Base FHIR R4 client. Thread-safe; reuses one HTTP connection pool.

    Subclasses set :attr:`name` and :attr:`fhir_path` and may override
    :meth:`_request` to add authorization.
    """

    name: str = "fhir"
    fhir_path: ClassVar[str] = ""
    """Path of the FHIR base under the server root, with a trailing slash (or empty)."""
    hosts_staff_identity: ClassVar[bool] = False
    """True when staff Practitioners live on this server, so bundles may reference
    them literally (``faxfhir_core.fhir_bundle.StaffReferences``)."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        base = base_url if base_url.endswith("/") else base_url + "/"
        self._log = logging.getLogger(f"faxfhir.fhir.{self.name}")
        self._http = httpx.Client(
            base_url=base,
            timeout=timeout_seconds,
            transport=transport,
            headers={"Accept": "application/fhir+json"},
        )

    # ------------------------------------------------------------------ transport

    def _send(
        self,
        method: str,
        path: str,
        *,
        headers: Mapping[str, str],
        params: Mapping[str, str] | None = None,
        content: bytes | None = None,
        json_body: Any = None,
    ) -> httpx.Response:
        try:
            return self._http.request(
                method, path, params=params, content=content, json=json_body, headers=headers
            )
        except httpx.HTTPError as exc:
            raise FHIRUnavailableError(type(exc).__name__) from None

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
        headers = {"Content-Type": content_type} if content_type else {}
        response = self._send(
            method, path, headers=headers, params=params, content=content, json_body=json_body
        )
        if response.status_code in (401, 403):
            raise FHIRAuthError(f"FHIR server refused credentials: {response.status_code}")
        return response

    # ------------------------------------------------------------------ FHIRAdapter

    def search_page(self, resource_type: str, params: Mapping[str, str]) -> SearchPage:
        """One page of a search, with every entry (matches and includes)."""
        started = time.perf_counter()
        # Search parameters can hold PHI: the span names the resource type only.
        with tracer().start_as_current_span(
            "fhir.search", attributes={"faxfhir.resource_type": resource_type}
        ) as span:
            response = self._request("GET", self.fhir_path + resource_type, params=params)
            span.set_attribute("http.response.status_code", response.status_code)
            if response.status_code >= 400:
                span.set_status(StatusCode.ERROR)
        raise_for_status(response)
        bundle = response.json()
        resources = tuple(
            entry["resource"] for entry in bundle.get("entry") or () if "resource" in entry
        )
        has_next = any(link.get("relation") == "next" for link in bundle.get("link") or ())
        self._log.info(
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

        Some servers answer 200 with an error status on every entry (Medplum's rate
        limiter does: each entry is 429); entry statuses are classified the same way.
        Only the status code and counts are logged, never the OperationOutcome.
        """
        started = time.perf_counter()
        with tracer().start_as_current_span(
            "fhir.transaction", attributes={"faxfhir.idempotency_key": idempotency_key}
        ) as span:
            response = self._request(
                "POST",
                self.fhir_path.rstrip("/"),
                json_body=bundle,
                content_type="application/fhir+json",
            )
            span.set_attribute("http.response.status_code", response.status_code)
            span.set_attribute("faxfhir.count", len(bundle.get("entry") or ()))
            if response.status_code >= 400:
                span.set_status(StatusCode.ERROR)
        raise_for_status(response)
        body = response.json()
        raise_for_entry_status(body)
        outcome = parse_transaction_response(bundle, body)
        self._log.info(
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


RETRYABLE_STATUSES = frozenset({409, 429})
"""4xx answers that mean "try again": a concurrency conflict and rate limiting."""


def _retryable(status: int) -> bool:
    return status in RETRYABLE_STATUSES or status >= 500


def raise_for_status(response: httpx.Response) -> None:
    status = response.status_code
    if _retryable(status):
        raise FHIRUnavailableError(f"FHIR server returned {status}")
    if status >= 400:
        # The OperationOutcome can echo search values, so only the status is kept.
        raise FHIRError(f"FHIR server returned {status}")


def raise_for_entry_status(body: Mapping[str, Any]) -> None:
    """A 200 transaction response whose entries failed: retry on 409, 429 and 5xx, else refuse."""
    codes = []
    for entry in body.get("entry") or ():
        status = str((entry.get("response") or {}).get("status", ""))
        if status[:3].isdigit():
            codes.append(int(status[:3]))
    failed = [code for code in codes if code >= 400]
    if not failed:
        return
    if any(_retryable(code) for code in failed):
        raise FHIRUnavailableError(f"FHIR transaction entries returned {max(failed)}")
    raise FHIRError(f"FHIR transaction entries returned {max(failed)}")
