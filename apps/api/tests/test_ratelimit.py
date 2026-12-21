"""Repeated bad signatures are cut off early; a provider with a valid one never is."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from faxfhir_api import ratelimit
from faxfhir_api.main import create_app
from faxfhir_api.ratelimit import FailureLimiter, client_key

from .test_ingest_api import PDF, settings, signed_headers


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_failures_are_given_back_over_a_minute() -> None:
    clock = Clock()
    limiter = FailureLimiter(6, clock=clock)
    for _ in range(6):
        assert limiter.retry_after("a") is None
        limiter.failed("a")
    assert limiter.retry_after("a") == 10  # one failure every ten seconds
    assert limiter.retry_after("b") is None  # others are not affected
    clock.now += 9
    assert limiter.retry_after("a") == 1
    clock.now += 1
    assert limiter.retry_after("a") is None
    clock.now += 60
    limiter.failed("a")
    assert limiter.retry_after("a") is None  # a clean slate again


def test_zero_switches_the_limit_off() -> None:
    limiter = FailureLimiter(0)
    for _ in range(100):
        limiter.failed("a")
    assert limiter.retry_after("a") is None


def test_memory_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ratelimit, "MAX_TRACKED", 3)
    limiter = FailureLimiter(1)
    for key in "abcd":
        limiter.failed(key)
    assert limiter.retry_after("a") is None  # forgotten
    assert limiter.retry_after("d") is not None


@pytest.mark.parametrize(
    ("host", "key"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("::ffff:203.0.113.7", "203.0.113.7"),
        ("2001:db8:1:2::9", "2001:db8:1:2::/64"),
        ("testclient", "unknown"),
        (None, "unknown"),
    ],
)
def test_client_key(host: str | None, key: str) -> None:
    assert client_key(host) == key


@pytest.mark.parametrize("route", ["/v1/webhooks/fax", "/v1/webhooks/email"])
def test_bad_signatures_end_in_429(route: str) -> None:
    client = TestClient(create_app(settings(webhook_failures_per_minute=3)))
    bad = signed_headers(PDF, secret="wrong")
    codes = [client.post(route, content=PDF, headers=bad).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 429, 429]
    refused = client.post(route, content=PDF, headers=bad)
    assert refused.json() == {"detail": {"reason": "too_many_failures"}}
    assert 1 <= int(refused.headers["Retry-After"]) <= 20
    assert client.get("/healthz").status_code == 200


def test_a_busy_provider_is_never_slowed_down() -> None:
    client = TestClient(create_app(settings(webhook_failures_per_minute=3)))
    codes = {
        client.post("/v1/webhooks/fax", content=PDF, headers=signed_headers(PDF)).status_code
        for _ in range(20)
    }
    assert codes == {503}  # accepted by the signature check; no database in this test
