from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from faxfhir_core.validators.base import Status
from faxfhir_platform.nppes import (
    HttpNppes,
    NpiRecord,
    NppesUnavailableError,
    StubNppes,
    check_npi_registry,
)

STUB = StubNppes(
    {
        "1234567893": {
            "npi": "1234567893",
            "first_name": "AMARA",
            "last_name": "OKAFOR",
            "credential": "MD",
            "enumeration_type": "NPI-1",
        }
    }
)


def test_registered_npi_with_matching_name() -> None:
    check = check_npi_registry("1234567893", "Amara Okafor, MD", STUB)
    assert (check.status, check.normalized) == (Status.OK, "1234567893")


def test_name_mismatch_is_a_warning() -> None:
    assert check_npi_registry("1234567893", "Rosa Petrov, NP", STUB).code == "name_mismatch"


def test_unregistered_and_missing() -> None:
    assert check_npi_registry("1999999999", "x", STUB).code == "not_registered"
    assert check_npi_registry(None, "x", STUB).status is Status.MISSING
    assert check_npi_registry("1234567893", None, STUB).code == "registered_name_unchecked"


def test_unavailable_registry_is_not_checked() -> None:
    class Down:
        def lookup(self, npi: str) -> NpiRecord | None:
            raise NppesUnavailableError

    assert check_npi_registry("1234567893", "x", Down()).status is Status.NOT_CHECKED


calls: list[str] = []


class _Registry(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        calls.append(self.path)
        if "number=1234567893" in self.path:
            body = {
                "result_count": 1,
                "results": [
                    {
                        "number": 1234567893,
                        "enumeration_type": "NPI-1",
                        "basic": {"first_name": "AMARA", "last_name": "OKAFOR"},
                    }
                ],
            }
        else:
            body = {"result_count": 0, "results": []}
        payload = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: object) -> None:
        """Quiet."""


@pytest.fixture
def registry_url() -> Iterator[str]:
    calls.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Registry)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/api/"
    server.shutdown()
    server.server_close()


def test_http_client_parses_and_caches(registry_url: str) -> None:
    client = HttpNppes(base_url=registry_url)
    record = client.lookup("1234567893")
    assert record is not None
    assert (record.last_name, record.enumeration_type) == ("OKAFOR", "NPI-1")
    assert client.lookup("1234567893") == record
    assert client.lookup("1000000004") is None
    assert len(calls) == 2  # the repeat lookup came from the cache
    assert "version=2.1" in calls[0]


def test_http_client_refuses_plain_http_off_loopback() -> None:
    with pytest.raises(ValueError, match="https"):
        HttpNppes(base_url="http://example.test/api/").lookup("1234567893")


def test_http_client_reports_unreachable_registry() -> None:
    client = HttpNppes(base_url="http://127.0.0.1:9/api/", timeout=0.5)
    with pytest.raises(NppesUnavailableError):
        client.lookup("1234567893")


def test_cache_is_bounded(registry_url: str) -> None:
    client = HttpNppes(base_url=registry_url, max_entries=2)
    for npi in ("1000000004", "1000000012", "1234567893"):
        client.lookup(npi)
    client.lookup("1000000004")  # evicted, fetched again
    assert len(calls) == 4
