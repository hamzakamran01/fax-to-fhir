"""Medplum adapter and bootstrap against a mocked HTTP transport (no network)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from faxfhir_platform.fhir import (
    FHIRAuthError,
    FHIRError,
    FHIRUnavailableError,
    MedplumClient,
    MedplumSettings,
    build_fhir_adapter,
)
from faxfhir_platform.fhir import bootstrap as boot

SETTINGS = MedplumSettings(base_url="http://medplum.test", client_id="cid", client_secret="sec")
PHI_NAME = "Quillfeather"


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def bundle(*resources: dict[str, object], next_link: bool = False) -> dict[str, object]:
    links = [{"relation": "next", "url": "http://medplum.test/next"}] if next_link else []
    return {"resourceType": "Bundle", "entry": [{"resource": r} for r in resources], "link": links}


def make_client(
    handler: Callable[[httpx.Request], httpx.Response], clock: Clock | None = None
) -> MedplumClient:
    return MedplumClient(SETTINGS, transport=httpx.MockTransport(handler), clock=clock or Clock())


def token_response(token: str = "t1", expires_in: int = 3600) -> httpx.Response:  # noqa: S107
    return httpx.Response(200, json={"access_token": token, "expires_in": expires_in})


def test_search_returns_resources_and_sends_bearer_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/oauth2/token":
            form = dict(x.split("=") for x in request.content.decode().split("&"))
            assert form == {
                "grant_type": "client_credentials",
                "client_id": "cid",
                "client_secret": "sec",
            }
            return token_response()
        assert request.headers["Authorization"] == "Bearer t1"
        assert request.url.path == "/fhir/R4/Patient"
        assert request.url.params["family"] == "Qui"
        return httpx.Response(
            200, json=bundle({"resourceType": "Patient", "id": "p1"}, next_link=True)
        )

    client = make_client(handler)
    page = client.search_page("Patient", {"family": "Qui"})
    assert [r["id"] for r in page.resources] == ["p1"]
    assert page.has_next
    assert client.search("Patient", {"family": "Qui"})[0]["id"] == "p1"
    assert sum(r.url.path == "/oauth2/token" for r in seen) == 1  # token cached


def test_token_is_refreshed_after_expiry_and_on_401() -> None:
    clock = Clock()
    tokens = iter(["t1", "t2", "t3"])
    rejected: set[str] = {"t2"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/token":
            return token_response(next(tokens), expires_in=120)
        if request.headers["Authorization"].removeprefix("Bearer ") in rejected:
            return httpx.Response(401)
        return httpx.Response(200, json=bundle())

    client = make_client(handler, clock)
    client.search("Patient", {})  # t1
    clock.now = 61  # past expiry minus the refresh margin
    client.search("Patient", {})  # t2 rejected, refreshed to t3
    assert client._token == "t3"


def test_persistent_401_is_an_auth_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/token":
            return token_response()
        return httpx.Response(401)

    with pytest.raises(FHIRAuthError):
        make_client(handler).search("Patient", {})


def test_rejected_credentials_are_an_auth_error() -> None:
    with pytest.raises(FHIRAuthError):
        make_client(lambda _: httpx.Response(401)).search("Patient", {})


@pytest.mark.parametrize(
    ("status", "error"),
    [(429, FHIRUnavailableError), (503, FHIRUnavailableError), (400, FHIRError)],
)
def test_server_errors_are_classified_without_echoing_the_body(
    status: int, error: type[Exception]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/token":
            return token_response()
        return httpx.Response(status, json={"issue": [{"diagnostics": PHI_NAME}]})

    with pytest.raises(error) as caught:
        make_client(handler).search("Patient", {"family": PHI_NAME})
    assert PHI_NAME not in str(caught.value)


def test_transport_failure_is_retryable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(FHIRUnavailableError):
        make_client(handler).search("Patient", {})


def test_search_logs_carry_no_search_values(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth2/token":
            return token_response()
        return httpx.Response(200, json=bundle({"resourceType": "Patient", "id": "p1"}))

    with caplog.at_level(logging.INFO, logger="faxfhir.fhir.medplum"):
        make_client(handler).search("Patient", {"family": PHI_NAME, "birthdate": "1961-04-02"})
    for record in caplog.records:
        flat = json.dumps(vars(record), default=str)
        assert PHI_NAME not in flat
        assert "1961-04-02" not in flat


TX_BUNDLE = {
    "resourceType": "Bundle",
    "type": "transaction",
    "entry": [
        {"fullUrl": "urn:uuid:a", "resource": {"resourceType": "Patient"}, "request": {}},
        {"fullUrl": "urn:uuid:b", "resource": {"resourceType": "Task"}, "request": {}},
    ],
}


def test_transact_posts_bundle_and_maps_ids() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/oauth2/token"):
            return token_response()
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "resourceType": "Bundle",
                "type": "transaction-response",
                "entry": [
                    {"response": {"status": "201 Created", "location": "Patient/p1/_history/1"}},
                    {"response": {"status": "200 OK", "location": "Task/t1/_history/3"}},
                ],
            },
        )

    result = make_client(handler).transact(bundle=TX_BUNDLE, idempotency_key="k")
    assert seen[0].url.path == "/fhir/R4"
    assert seen[0].headers["content-type"] == "application/fhir+json"
    assert dict(result.resource_ids) == {"urn:uuid:a": "Patient/p1", "urn:uuid:b": "Task/t1"}
    assert (result.created, result.created_count, result.existing_count) == (True, 1, 1)


@pytest.mark.parametrize(
    ("status", "error"),
    [(503, FHIRUnavailableError), (429, FHIRUnavailableError), (400, FHIRError)],
)
def test_transact_classifies_failures(status: int, error: type[Exception]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/oauth2/token"):
            return token_response()
        return httpx.Response(status, json={"issue": [{"diagnostics": "Quillfeather"}]})

    with pytest.raises(error) as caught:
        make_client(handler).transact(bundle=TX_BUNDLE, idempotency_key="k")
    assert "Quillfeather" not in str(caught.value)


@pytest.mark.parametrize(
    ("entry_status", "error"),
    [
        ("429 Too Many Requests", FHIRUnavailableError),
        ("503 Service Unavailable", FHIRUnavailableError),
        ("412 Precondition Failed", FHIRError),
        ("400 Bad Request", FHIRError),
    ],
)
def test_transact_classifies_failed_entries_in_a_200_response(
    entry_status: str, error: type[Exception]
) -> None:
    """Medplum's rate limiter answers 200 with every entry 429: that must be retried."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/oauth2/token"):
            return token_response()
        failed = {
            "response": {
                "status": entry_status,
                "outcome": {"issue": [{"diagnostics": "Quillfeather"}]},
            }
        }
        return httpx.Response(
            200,
            json={"resourceType": "Bundle", "type": "transaction-response", "entry": [failed] * 2},
        )

    with pytest.raises(error) as caught:
        make_client(handler).transact(bundle=TX_BUNDLE, idempotency_key="k")
    assert type(caught.value) is error
    assert "Quillfeather" not in str(caught.value)


def test_build_adapter_needs_both_credentials() -> None:
    assert build_fhir_adapter({}) is None
    assert build_fhir_adapter({"FAXFHIR_MEDPLUM_CLIENT_ID": "x"}) is None
    adapter = build_fhir_adapter(
        {"FAXFHIR_MEDPLUM_CLIENT_ID": "x", "FAXFHIR_MEDPLUM_CLIENT_SECRET": "y"}
    )
    assert adapter is not None
    assert adapter.name == "medplum"


# --------------------------------------------------------------------------- bootstrap


class FakeMedplum:
    """Just enough of Medplum's auth and admin API for the bootstrap flow."""

    def __init__(self, *, project_exists: bool, client_exists: bool) -> None:
        self.project_exists = project_exists
        self.clients: dict[str, dict[str, object]] = {}
        if client_exists:
            self.clients[boot.CLIENT_NAME] = {"id": "c1", "secret": "s1"}
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(path)
        body = (
            json.loads(request.content)
            if request.headers.get("content-type") == "application/json"
            else {}
        )
        if path == "/auth/login":
            if body.get("projectId") == "new" or not self.project_exists:
                return httpx.Response(
                    200,
                    json={"login": "L", "code": "super-admin-code"}
                    if "projectId" not in body
                    else {"login": "L"},
                )
            return httpx.Response(
                200,
                json={
                    "login": "L",
                    "memberships": [
                        {"id": "m0", "project": {"display": "Super Admin"}},
                        {"id": "m1", "project": {"display": boot.PROJECT_NAME}},
                    ],
                },
            )
        if path == "/auth/profile":
            assert body["profile"] == "m1"
            return httpx.Response(200, json={"code": "project-code"})
        if path == "/auth/newproject":
            self.project_exists = True
            return httpx.Response(200, json={"code": "project-code"})
        if path == "/oauth2/token":
            assert b"code=project-code" in request.content
            return httpx.Response(
                200, json={"access_token": "a", "project": {"reference": "Project/p9"}}
            )
        if path == "/fhir/R4/ClientApplication":
            found = self.clients.get(request.url.params["name:exact"])
            entries = [{"resource": found}] if found else []
            return httpx.Response(200, json={"resourceType": "Bundle", "entry": entries})
        if path == "/admin/projects/p9/client":
            ident = {boot.CLIENT_NAME: "c1", boot.WEB_CLIENT_NAME: "w1"}.get(body["name"], "m1")
            self.clients[body["name"]] = {**body, "id": ident, "secret": f"secret-{ident}"}
            if ident == "c1":
                self.clients[body["name"]]["secret"] = "s1"
            return httpx.Response(201, json=self.clients[body["name"]])
        if path.startswith("/fhir/R4/ClientApplication/") and request.method == "PUT":
            updated = json.loads(request.content)
            self.clients[updated["name"]] = updated
            return httpx.Response(200, json=updated)
        return httpx.Response(404)


def run_bootstrap(
    fake: FakeMedplum, redirect_uri: str = boot.WEB_REDIRECT_URI
) -> boot.BootstrapResult:
    return boot.bootstrap(
        "http://medplum.test/",
        email="e",
        password="p",
        redirect_uri=redirect_uri,
        transport=httpx.MockTransport(fake),
    )


def test_bootstrap_creates_project_and_client_once() -> None:
    fake = FakeMedplum(project_exists=False, client_exists=False)
    expected = boot.BootstrapResult("c1", "s1", "w1", "m1")
    assert run_bootstrap(fake) == expected
    assert "/auth/newproject" in fake.calls
    assert fake.calls.count("/admin/projects/p9/client") == 3
    web = fake.clients[boot.WEB_CLIENT_NAME]
    assert web["redirectUri"] == boot.WEB_REDIRECT_URI
    assert web["accessTokenLifetime"] == "15m"
    assert web["pkceOptional"] is False
    mcp = fake.clients[boot.MCP_CLIENT_NAME]
    assert mcp["redirectUri"] == boot.DEFAULT_MCP_REDIRECT_URI
    assert mcp["accessTokenLifetime"] == "15m"
    assert mcp["pkceOptional"] is False

    fake.calls.clear()
    assert run_bootstrap(fake) == expected
    assert "/auth/newproject" not in fake.calls
    assert "/admin/projects/p9/client" not in fake.calls
    assert not any(c.startswith("/fhir/R4/ClientApplication/") for c in fake.calls)


def test_bootstrap_moves_the_web_client_to_a_new_public_url() -> None:
    fake = FakeMedplum(project_exists=False, client_exists=False)
    run_bootstrap(fake)
    public = boot.web_redirect_uri("https://app.demo.example/")
    assert public == "https://app.demo.example/auth/callback"

    fake.calls.clear()
    run_bootstrap(fake, public)
    assert "/fhir/R4/ClientApplication/w1" in fake.calls
    assert fake.clients[boot.WEB_CLIENT_NAME]["redirectUri"] == public
    assert fake.clients[boot.WEB_CLIENT_NAME]["pkceOptional"] is False


@pytest.mark.parametrize("url", ["ftp://app.example/", "app.example", "https:///x"])
def test_web_redirect_uri_needs_an_absolute_http_url(url: str) -> None:
    with pytest.raises(boot.BootstrapError):
        boot.web_redirect_uri(url)


def test_bootstrap_surfaces_http_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr(boot.time, "sleep", waits.append)
    with pytest.raises(boot.BootstrapError, match="admin login failed with HTTP 429"):
        boot.bootstrap(
            "http://medplum.test/",
            email="e",
            password="p",
            transport=httpx.MockTransport(lambda _: httpx.Response(429)),
        )
    assert len(waits) == boot.MAX_RATE_LIMIT_RETRIES


@pytest.mark.parametrize(
    ("headers", "wait"),
    [
        ({"retry-after": "7"}, 7.0),
        ({"ratelimit": '"requests";r=0;t=42'}, 42.0),
        ({"ratelimit": '"requests";r=0;t=900'}, boot.MAX_RATE_LIMIT_WAIT_S),
        ({"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"}, 5.0),
        ({}, 5.0),
    ],
)
def test_rate_limit_wait_follows_the_server(headers: dict[str, str], wait: float) -> None:
    assert boot.rate_limit_wait(httpx.Response(429, headers=headers)) == wait


def test_rate_limited_requests_are_retried_after_the_advertised_wait() -> None:
    answers = iter(
        [
            httpx.Response(429, headers={"ratelimit": '"requests";r=0;t=3'}),
            httpx.Response(429, headers={"retry-after": "1"}),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    seen: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return next(answers)

    waits: list[float] = []
    transport = boot.RateLimitRetryTransport(httpx.MockTransport(handler), sleep=waits.append)
    with httpx.Client(base_url="http://medplum.test/", transport=transport) as http:
        response = http.post("auth/login", json={"email": "e"})
    assert response.status_code == 200
    assert waits == [3.0, 1.0]
    assert len(seen) == 3
    assert len(set(seen)) == 1  # the same body each time


def test_bootstrap_refuses_remote_hosts(capsys: pytest.CaptureFixture[str]) -> None:
    assert boot.main(["--base-url", "https://ehr.example.org/"]) == 2
    assert "refusing non-local" in capsys.readouterr().err


def test_env_file_is_written_without_printing_the_secret(tmp_path: Path) -> None:
    target = tmp_path / "infra" / ".env.medplum"
    boot.write_env_file(
        target, {"FAXFHIR_MEDPLUM_CLIENT_ID": "c1", "FAXFHIR_MEDPLUM_CLIENT_SECRET": "s1"}
    )
    lines = target.read_text(encoding="utf-8").splitlines()
    assert lines[1:] == ["FAXFHIR_MEDPLUM_CLIENT_ID=c1", "FAXFHIR_MEDPLUM_CLIENT_SECRET=s1"]


def test_web_session_secret_is_created_once(tmp_path: Path) -> None:
    target = tmp_path / ".env.web"
    assert boot.ensure_web_session_secret(target)
    first = target.read_text(encoding="utf-8")
    assert "FAXFHIR_WEB_SESSION_SECRET=" in first
    assert len(first.split("FAXFHIR_WEB_SESSION_SECRET=")[1].strip()) >= 32
    assert not boot.ensure_web_session_secret(target)
    assert target.read_text(encoding="utf-8") == first


def test_mcp_approval_secret_is_created_once(tmp_path: Path) -> None:
    target = tmp_path / ".env.mcp"
    assert boot.ensure_mcp_approval_secret(target) is True
    first = target.read_text(encoding="utf-8")
    assert "FAXFHIR_MCP_APPROVAL_SECRET=" in first
    assert len(first.split("FAXFHIR_MCP_APPROVAL_SECRET=")[1].strip()) >= 32
    assert boot.ensure_mcp_approval_secret(target) is False
    assert target.read_text(encoding="utf-8") == first
