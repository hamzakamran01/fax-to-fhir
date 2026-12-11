"""Calls from the MCP server to the FaxToFHIR API and Medplum, as the signed-in staff member.

The MCP server holds no database or FHIR credentials of its own. Each call carries
the caller's bearer token, so the API applies its role checks, idempotency and
audit trail, and Medplum applies its own access policy to patient search. Error
bodies are reduced to a status and a reason code; values never leave here in an
exception.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx

TIMEOUT = httpx.Timeout(10.0, connect=5.0)
MAX_PATIENTS = 10


class BackendError(Exception):
    def __init__(self, status: int, reason: str) -> None:
        super().__init__(f"{status} {reason}")
        self.status = status
        self.reason = reason


class Backend:
    def __init__(
        self, *, api_url: str, fhir_url: str, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._api = api_url.rstrip("/")
        self._fhir = fhir_url.rstrip("/")
        self._transport = transport

    async def _request(
        self,
        method: str,
        url: str,
        token: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        sent = {"Authorization": f"Bearer {token}", "Accept": "application/json", **(headers or {})}
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=TIMEOUT) as client:
                response = await client.request(method, url, params=params, json=json, headers=sent)
        except httpx.HTTPError:
            raise BackendError(503, "backend_unavailable") from None
        if response.is_success:
            return response.json()
        raise BackendError(response.status_code, _reason(response))

    async def me(self, token: str) -> dict[str, Any]:
        body: dict[str, Any] = await self._request("GET", f"{self._api}/v1/me", token)
        return body

    async def queue(
        self, token: str, *, limit: int, priority: list[str], assigned: str
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit, "assigned": assigned}
        if priority:
            params["priority"] = priority
        body: dict[str, Any] = await self._request(
            "GET", f"{self._api}/v1/queue", token, params=params
        )
        return body

    async def document(self, token: str, document_id: uuid.UUID) -> dict[str, Any]:
        body: dict[str, Any] = await self._request(
            "GET", f"{self._api}/v1/documents/{document_id}", token
        )
        return body

    async def outreach(self, token: str, document_id: uuid.UUID) -> dict[str, Any]:
        body: dict[str, Any] = await self._request(
            "GET", f"{self._api}/v1/documents/{document_id}/outreach", token
        )
        return body

    async def letter(
        self,
        token: str,
        document_id: uuid.UUID,
        *,
        segment_no: int,
        items: list[str],
        request_id: uuid.UUID,
    ) -> str:
        body = await self._request(
            "GET",
            f"{self._api}/v1/documents/{document_id}/outreach/letter",
            token,
            params={
                "segment_no": segment_no,
                "items": ",".join(items),
                "request_id": str(request_id),
            },
        )
        return str(body["letter"])

    async def request_outreach(
        self,
        token: str,
        document_id: uuid.UUID,
        *,
        segment_no: int,
        items: list[str],
        letter: str,
        request_id: uuid.UUID,
    ) -> dict[str, Any]:
        body: dict[str, Any] = await self._request(
            "POST",
            f"{self._api}/v1/documents/{document_id}/outreach",
            token,
            json={"segment_no": segment_no, "items": items, "letter": letter},
            headers={"Idempotency-Key": str(request_id)},
        )
        return body

    async def search_patients(self, token: str, params: dict[str, str]) -> list[dict[str, Any]]:
        bundle = await self._request(
            "GET",
            f"{self._fhir}/Patient",
            token,
            params={**params, "_count": str(MAX_PATIENTS)},
        )
        entries = bundle.get("entry", []) if isinstance(bundle, dict) else []
        return [
            e["resource"]
            for e in entries[:MAX_PATIENTS]
            if isinstance(e, dict) and isinstance(e.get("resource"), dict)
        ]


def _reason(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return f"http_{response.status_code}"
    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, dict) and isinstance(detail.get("reason"), str):
        return str(detail["reason"])
    if isinstance(body, dict) and body.get("resourceType") == "OperationOutcome":
        return "fhir_refused"
    return f"http_{response.status_code}"
