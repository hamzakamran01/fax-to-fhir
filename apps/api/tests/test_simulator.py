"""The simulator signs requests the api accepts. Runs against a real local HTTP server."""

from __future__ import annotations

import tempfile
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from faxfhir_api.simulator import main, send
from faxfhir_core.ingest import SIGNATURE_HEADER, TIMESTAMP_HEADER, verify

SECRET = "sim-secret"
received: list[tuple[str, bytes, dict[str, str]]] = []


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        received.append((self.path, body, dict(self.headers)))
        try:
            verify(
                secrets=[SECRET],
                timestamp_header=self.headers.get(TIMESTAMP_HEADER),
                signature_header=self.headers.get(SIGNATURE_HEADER),
                body=body,
                now=time.time(),
            )
            status, payload = 202, b'{"document_id": "x", "duplicate": false}'
        except Exception:
            status, payload = 401, b'{"detail": {"reason": "bad_signature"}}'
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: object) -> None:
        """Quiet."""


@pytest.fixture
def workdir() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as name:
        yield Path(name)


@pytest.fixture
def server() -> Iterator[str]:
    received.clear()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def test_send_signs_the_body(server: str) -> None:
    status, _ = send(server, SECRET, b"%PDF-1.7 synthetic")
    assert status == 202
    path, body, _headers = received[0]
    assert (path, body) == ("/v1/webhooks/fax", b"%PDF-1.7 synthetic")


def test_wrong_secret_is_reported(server: str) -> None:
    status, text = send(server, "other", b"%PDF-")
    assert status == 401
    assert "bad_signature" in text


def test_cli_sends_each_file_n_times(
    server: str, workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sample = workdir / "synthetic.pdf"
    sample.write_bytes(b"%PDF-1.7 synthetic")
    monkeypatch.setenv("FAXFHIR_WEBHOOK_SECRETS", f"{SECRET},older")
    assert main([str(sample), "--url", server, "--repeat", "2"]) == 0
    assert len(received) == 2


def test_cli_requires_a_secret(workdir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FAXFHIR_WEBHOOK_SECRETS", raising=False)
    sample = workdir / "a.pdf"
    sample.write_bytes(b"%PDF-")
    assert main([str(sample)]) == 2
