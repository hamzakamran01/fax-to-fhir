"""HAPI FHIR adapter and target selection against a mocked HTTP transport (no network)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable

import httpx
import pytest

from faxfhir_core.providers import FHIRAdapter
from faxfhir_platform.fhir import (
    FHIRAuthError,
    FHIRError,
    FHIRUnavailableError,
    HapiClient,
    HapiSettings,
    MedplumClient,
    build_fhir_adapter,
)

PHI_NAME = "Quillfeather"

TX_BUNDLE = {
    "resourceType": "Bundle",
    "type": "transaction",
    "entry": [
        {"fullUrl": "urn:uuid:a", "resource": {"resourceType": "Patient"}, "request": {}},
        {"fullUrl": "urn:uuid:b", "resource": {"resourceType": "Provenance"}, "request": {}},
    ],
}


def make_client(
    handler: Callable[[httpx.Request], httpx.Response], *, token: str = ""
) -> HapiClient:
    settings = HapiSettings(base_url="http://hapi.test/fhir", bearer_token=token)
    return HapiClient(settings, transport=httpx.MockTransport(handler))


def tx_response(*statuses: str) -> httpx.Response:
    entries = [
        {"response": {"status": status, "location": f"Type{i}/{i}/_history/1"}}
        for i, status in enumerate(statuses)
    ]
    return httpx.Response(
        200, json={"resourceType": "Bundle", "type": "transaction-response", "entry": entries}
    )


def test_is_a_fhir_adapter() -> None:
    assert isinstance(make_client(lambda r: httpx.Response(200)), FHIRAdapter)
    assert HapiClient.name == "hapi"


def test_search_uses_the_fhir_base_without_auth_by_default() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "resourceType": "Bundle",
                "entry": [{"resource": {"resourceType": "Patient", "id": "p1"}}],
                "link": [{"relation": "next", "url": "http://hapi.test/fhir?page=2"}],
            },
        )

    page = make_client(handler).search_page("Patient", {"family": "Doe"})
    assert [r["id"] for r in page.resources] == ["p1"]
    assert page.has_next
    assert seen[0].url.path == "/fhir/Patient"
    assert seen[0].url.params["family"] == "Doe"
    assert "authorization" not in seen[0].headers
    assert seen[0].headers["accept"] == "application/fhir+json"


def test_bearer_token_is_sent_when_configured() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"resourceType": "Bundle"})

    make_client(handler, token="gateway-token").search("Patient", {})
    assert seen[0].headers["authorization"] == "Bearer gateway-token"


def test_bearer_token_is_not_in_the_settings_repr() -> None:
    settings = HapiSettings(base_url="http://hapi.test/fhir", bearer_token="gateway-token")
    assert "gateway-token" not in repr(settings)


def test_transact_posts_to_the_base_and_counts_created_and_existing() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return tx_response("201 Created", "200 OK")

    result = make_client(handler).transact(bundle=TX_BUNDLE, idempotency_key="k1")
    assert seen[0].method == "POST"
    assert seen[0].url.path.rstrip("/") == "/fhir"
    assert seen[0].headers["content-type"] == "application/fhir+json"
    assert json.loads(seen[0].content) == TX_BUNDLE
    assert dict(result.resource_ids) == {"urn:uuid:a": "Type0/0", "urn:uuid:b": "Type1/1"}
    assert (result.created_count, result.existing_count, result.created) == (1, 1, True)


def test_replay_that_matches_everything_reports_nothing_created() -> None:
    result = make_client(lambda r: tx_response("200 OK", "200 OK")).transact(
        bundle=TX_BUNDLE, idempotency_key="k1"
    )
    assert result.created is False
    assert result.created_count == 0


@pytest.mark.parametrize("status", [401, 403])
def test_refused_credentials_raise_auth_error(status: int) -> None:
    with pytest.raises(FHIRAuthError):
        make_client(lambda r: httpx.Response(status)).search("Patient", {})


@pytest.mark.parametrize("status", [409, 429, 500, 503])
def test_overload_and_server_errors_are_retryable(status: int) -> None:
    with pytest.raises(FHIRUnavailableError):
        make_client(lambda r: httpx.Response(status)).transact(
            bundle=TX_BUNDLE, idempotency_key="k1"
        )


def test_a_rejected_bundle_is_not_retryable() -> None:
    with pytest.raises(FHIRError) as info:
        make_client(lambda r: httpx.Response(412)).transact(bundle=TX_BUNDLE, idempotency_key="k1")
    assert not isinstance(info.value, FHIRUnavailableError)


def test_failed_entries_in_a_200_response_are_classified() -> None:
    with pytest.raises(FHIRError):
        make_client(lambda r: tx_response("201 Created", "400 Bad Request")).transact(
            bundle=TX_BUNDLE, idempotency_key="k1"
        )


def test_transport_errors_are_retryable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(FHIRUnavailableError):
        make_client(handler).search("Patient", {})


def test_logs_carry_no_search_values(caplog: pytest.LogCaptureFixture) -> None:
    client = make_client(lambda r: httpx.Response(200, json={"resourceType": "Bundle"}))
    with caplog.at_level(logging.INFO, logger="faxfhir.fhir.hapi"):
        client.search("Patient", {"family": PHI_NAME, "birthdate": "1961-04-02"})
    assert caplog.records
    for record in caplog.records:
        flat = json.dumps(vars(record), default=str)
        assert PHI_NAME not in flat
        assert "1961-04-02" not in flat


# --------------------------------------------------------------------------- target selection


def test_default_target_is_medplum() -> None:
    env = {"FAXFHIR_MEDPLUM_CLIENT_ID": "c", "FAXFHIR_MEDPLUM_CLIENT_SECRET": "s"}
    assert isinstance(build_fhir_adapter(env), MedplumClient)


def test_hapi_target_needs_a_base_url() -> None:
    assert build_fhir_adapter({"FAXFHIR_FHIR_TARGET": "hapi"}) is None
    adapter = build_fhir_adapter(
        {"FAXFHIR_FHIR_TARGET": " HAPI ", "FAXFHIR_HAPI_BASE_URL": "http://hapi:8080/fhir"}
    )
    assert isinstance(adapter, HapiClient)


def test_hapi_target_ignores_medplum_credentials() -> None:
    env = {
        "FAXFHIR_FHIR_TARGET": "hapi",
        "FAXFHIR_MEDPLUM_CLIENT_ID": "c",
        "FAXFHIR_MEDPLUM_CLIENT_SECRET": "s",
    }
    assert build_fhir_adapter(env) is None


def test_unknown_target_is_refused() -> None:
    with pytest.raises(ValueError, match="FAXFHIR_FHIR_TARGET"):
        build_fhir_adapter({"FAXFHIR_FHIR_TARGET": "hapy"})
