"""A FHIR endpoint that can hold a request at a chosen moment, for crash tests (PLAN.md 3.7).

Workers talk to it through the real :class:`MedplumClient`. A test arms a
:class:`Hold` for the next token or transaction request and learns, through
``hold.arrived``, the exact moment to kill the worker:

* ``before``: the request reached the endpoint but was not applied; after the
  kill it is dropped, as if the connection died on the way.
* ``after``: the request was applied (the FHIR server committed it) and the
  response is held; after the kill it is lost. The classic lost response.

Behind the endpoint sits either :class:`ConditionalBackend`, an in-memory server
with conditional-create semantics that records every write that was *not*
conditional (a duplicate waiting to happen), or :class:`UpstreamBackend`, a pass
through to a real Medplum for live runs.

Synthetic data only. Nothing here logs request bodies.
"""

from __future__ import annotations

import json
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Literal, Protocol

import httpx

Kind = Literal["token", "transaction"]
When = Literal["before", "after"]


@dataclass(frozen=True, slots=True)
class Reply:
    status: int
    body: bytes
    content_type: str = "application/fhir+json"


class Backend(Protocol):
    def handle(self, method: str, path: str, headers: dict[str, str], body: bytes) -> Reply: ...


# --------------------------------------------------------------------------- backends


class ConditionalBackend:
    """Conditional create on every ``ifNoneExist``; flags any other write."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.ids: dict[str, str] = {}
        """``<type>?<ifNoneExist>`` to ``<type>/<id>``."""
        self.creates: Counter[str] = Counter()
        """How many times each condition produced a new resource. Must stay at 1."""
        self.violations: list[str] = []
        """Writes that were not conditional creates, by method and path only."""
        self.transactions = 0
        self.applied = 0
        """Transactions applied (a transaction may be applied and its response lost)."""

    def handle(self, method: str, path: str, headers: dict[str, str], body: bytes) -> Reply:
        if path.endswith("/oauth2/token"):
            return _json(200, {"access_token": "chaos-token", "expires_in": 3600})
        if method == "POST" and path.rstrip("/").endswith("/fhir/R4"):
            return self._transaction(json.loads(body))
        if method == "GET":
            return _json(200, {"resourceType": "Bundle", "type": "searchset", "entry": []})
        with self._lock:
            self.violations.append(f"{method} {path}")
        return _json(405, {"resourceType": "OperationOutcome"})

    def _transaction(self, bundle: dict[str, Any]) -> Reply:
        with self._lock:
            self.transactions += 1
            entries = []
            for entry in bundle.get("entry") or []:
                request = entry.get("request") or {}
                resource_type = entry["resource"]["resourceType"]
                condition = request.get("ifNoneExist")
                if request.get("method") != "POST" or not condition:
                    self.violations.append(f"unconditional {resource_type} in transaction")
                    condition = f"unconditional-{len(self.violations)}"
                key = f"{resource_type}?{condition}"
                if key in self.ids:
                    status = "200 OK"
                else:
                    self.ids[key] = f"{resource_type}/{len(self.ids) + 1}"
                    self.creates[key] += 1
                    status = "201 Created"
                entries.append(
                    {"response": {"status": status, "location": f"{self.ids[key]}/_history/1"}}
                )
            self.applied += 1
        return _json(
            200, {"resourceType": "Bundle", "type": "transaction-response", "entry": entries}
        )

    def count(self, resource_type: str) -> int:
        with self._lock:
            return sum(1 for key in self.ids if key.startswith(f"{resource_type}?"))


class UpstreamBackend:
    """Forward to a real FHIR server (Medplum) for live crash runs."""

    def __init__(self, base_url: str) -> None:
        self._http = httpx.Client(base_url=base_url.rstrip("/") + "/", timeout=30.0)
        self._lock = threading.Lock()
        self.transactions = 0
        self.applied = 0
        self.throttled = 0
        """Transactions answered 200 with every entry 429 (Medplum's rate limiter)."""
        self.violations: list[str] = []

    def handle(self, method: str, path: str, headers: dict[str, str], body: bytes) -> Reply:
        is_transaction = method == "POST" and path.rstrip("/").endswith("/fhir/R4")
        if method not in ("GET", "HEAD") and not is_transaction and "oauth2/token" not in path:
            with self._lock:
                self.violations.append(f"{method} {path}")
        forwarded = {
            k: v for k, v in headers.items() if k.lower() in ("authorization", "content-type")
        }
        response = self._http.request(method, path.lstrip("/"), headers=forwarded, content=body)
        if is_transaction:
            ok = response.status_code == 200 and not _entry_failed(response.json())
            with self._lock:
                self.transactions += 1
                self.applied += ok
                self.throttled += response.status_code == 429 or (
                    response.status_code == 200 and _entry_failed(response.json(), code="429")
                )
        return Reply(
            response.status_code,
            response.content,
            response.headers.get("content-type", "application/json"),
        )

    def close(self) -> None:
        self._http.close()


def _entry_failed(body: dict[str, Any], *, code: str | None = None) -> bool:
    """True when an entry of a transaction response did not succeed (or failed with ``code``)."""
    for entry in body.get("entry") or []:
        status = str((entry.get("response") or {}).get("status", ""))
        if code is not None and status.startswith(code):
            return True
        if code is None and not status.startswith("2"):
            return True
    return False


def _json(status: int, body: dict[str, Any]) -> Reply:
    return Reply(status, json.dumps(body).encode())


# --------------------------------------------------------------------------- holds


@dataclass
class Hold:
    """Stop the next matching request at ``when`` until :meth:`release`."""

    kind: Kind
    when: When
    delay_before: float = 0.0
    """Sleep this long before applying (random-kill runs)."""
    delay_after: float = 0.0
    """Sleep this long after applying, before replying."""
    block: bool = True
    arrived: threading.Event = field(default_factory=threading.Event)
    applied: threading.Event = field(default_factory=threading.Event)
    _released: threading.Event = field(default_factory=threading.Event)
    _drop: bool = False

    def release(self, *, drop: bool) -> None:
        """Let the request go on (``drop=False``) or abandon it (the client is dead)."""
        self._drop = drop
        self._released.set()

    def wait_released(self) -> bool:
        """True when the request should go on."""
        if not self.block:
            return True
        self._released.wait(timeout=60)
        return not self._drop


class ChaosFHIRServer:
    """Threaded HTTP server on 127.0.0.1 with one armable :class:`Hold`."""

    def __init__(self, backend: Backend) -> None:
        self.backend = backend
        self._hold: Hold | None = None
        self._lock = threading.Lock()
        self.token_requests = 0
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                return  # never print request lines

            def _serve(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                kind: Kind | None = None
                if self.path.endswith("/oauth2/token"):
                    kind = "token"
                    with server._lock:
                        server.token_requests += 1
                elif self.command == "POST" and self.path.rstrip("/").endswith("/fhir/R4"):
                    kind = "transaction"
                hold = server._take(kind)
                if hold is not None:
                    hold.arrived.set()
                    time.sleep(hold.delay_before)
                    if hold.when == "before" and not hold.wait_released():
                        self.close_connection = True
                        return
                headers = {k: v for k, v in self.headers.items()}
                reply = server.backend.handle(self.command, self.path, headers, body)
                if hold is not None:
                    hold.applied.set()
                    time.sleep(hold.delay_after)
                    if hold.when == "after" and not hold.wait_released():
                        self.close_connection = True
                        return
                try:
                    self.send_response(reply.status)
                    self.send_header("Content-Type", reply.content_type)
                    self.send_header("Content-Length", str(len(reply.body)))
                    self.end_headers()
                    self.wfile.write(reply.body)
                except OSError:
                    self.close_connection = True  # the worker was killed meanwhile

            do_GET = do_POST = do_PUT = _serve  # noqa: N815

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host!s}:{port}/"

    def arm(self, hold: Hold) -> Hold:
        with self._lock:
            self._hold = hold
        return hold

    def disarm(self) -> None:
        with self._lock:
            hold, self._hold = self._hold, None
        if hold is not None:
            hold.release(drop=True)

    def _take(self, kind: Kind | None) -> Hold | None:
        with self._lock:
            if kind is None or self._hold is None or self._hold.kind != kind:
                return None
            hold, self._hold = self._hold, None
            return hold

    def __enter__(self) -> ChaosFHIRServer:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.disarm()
        self._server.shutdown()
        self._server.server_close()
