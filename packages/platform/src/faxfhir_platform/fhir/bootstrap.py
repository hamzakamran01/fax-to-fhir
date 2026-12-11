"""Bootstrap a local Medplum for FaxToFHIR: one project, three client applications.

``faxfhir-medplum-bootstrap`` (or ``just medplum-bootstrap``):

1. signs in as the local Medplum super admin (Medplum's documented dev defaults,
   overridable with ``MEDPLUM_ADMIN_EMAIL`` and ``MEDPLUM_ADMIN_PASSWORD``);
2. finds or creates the project ``FaxToFHIR EHR (local)``, so the clinic's synthetic
   records never mix with Medplum's super admin project;
3. finds or creates the client application ``faxfhir-worker`` in it (confidential,
   client credentials, used by the worker for FHIR search and writes);
4. finds or creates ``faxfhir-web``: the staff sign-in client (public, PKCE,
   15-minute access tokens, redirect to the web app's callback, which follows
   ``--web-base-url`` or ``FAXFHIR_WEB_BASE_URL``);
5. finds or creates ``faxfhir-mcp``: the same kind of staff sign-in client for MCP
   clients (redirect ``--mcp-redirect-uri`` or ``FAXFHIR_MCP_REDIRECT_URI``, the MCP
   Inspector's callback by default);
6. creates the web session cookie key once in ``infra/.env.web`` (web only) and the
   MCP approval token key once in ``infra/.env.mcp`` (MCP server only);
7. writes the worker credentials to ``infra/.env.medplum`` (gitignored, mode 0600,
   loaded by the worker only) and the staff client ids to ``infra/.env.auth`` (loaded
   by the API, which never sees the worker secret). Secrets are never printed.

Idempotent: running it again reuses the project and clients. It refuses any
server that is not on localhost unless ``--allow-remote`` is given.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import re
import secrets
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

PROJECT_NAME = "FaxToFHIR EHR (local)"
CLIENT_NAME = "faxfhir-worker"
WEB_CLIENT_NAME = "faxfhir-web"
MCP_CLIENT_NAME = "faxfhir-mcp"
DEFAULT_MCP_REDIRECT_URI = "http://localhost:6274/oauth/callback"
"""The MCP Inspector's OAuth callback; set your MCP client's own for real use."""
DEFAULT_WEB_BASE_URL = "http://localhost:3100/"
WEB_REDIRECT_URI = DEFAULT_WEB_BASE_URL + "auth/callback"
STAFF_TOKEN_LIFETIME = "15m"  # noqa: S105  a duration, not a secret
DEFAULT_ADMIN_EMAIL = "admin@example.com"
DEFAULT_ADMIN_PASSWORD = "medplum_admin"  # noqa: S105  Medplum's public local-dev default
DEFAULT_OUTPUT = Path("infra/.env.medplum")
AUTH_OUTPUT_NAME = ".env.auth"
WEB_OUTPUT_NAME = ".env.web"
MCP_OUTPUT_NAME = ".env.mcp"
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "medplum-server"})


class BootstrapError(RuntimeError):
    pass


MAX_RATE_LIMIT_RETRIES = 5
MAX_RATE_LIMIT_WAIT_S = 60.0
_RATE_LIMIT_WINDOW = re.compile(r"(?:^|;)\s*t=(\d+)")


def rate_limit_wait(response: httpx.Response) -> float:
    """Seconds Medplum asks a client to wait after a 429, capped.

    Reads ``Retry-After`` (seconds) or the ``RateLimit`` header's ``t=`` (seconds
    until the window resets); defaults to five seconds.
    """
    retry_after = response.headers.get("retry-after", "").strip()
    if retry_after.isdigit():
        return min(float(retry_after), MAX_RATE_LIMIT_WAIT_S)
    window = _RATE_LIMIT_WINDOW.search(response.headers.get("ratelimit", ""))
    if window:
        return min(float(window.group(1)), MAX_RATE_LIMIT_WAIT_S)
    return 5.0


class RateLimitRetryTransport(httpx.BaseTransport):
    """Retries a request answered 429 after the server's advertised wait.

    Medplum rate-limits ``/auth`` and ``/oauth2`` per client address, and a setup
    run signs in several times within a minute. The requests retried here are
    sign-in and admin calls that a 429 refused before doing anything.
    """

    def __init__(
        self,
        inner: httpx.BaseTransport | None = None,
        *,
        sleep: Callable[[float], None] | None = None,
        retries: int = MAX_RATE_LIMIT_RETRIES,
    ) -> None:
        self._inner = inner or httpx.HTTPTransport()
        self._sleep = sleep or time.sleep
        self._retries = retries

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._inner.handle_request(request)
        for _ in range(self._retries):
            if response.status_code != 429:
                break
            response.read()
            wait = rate_limit_wait(response)
            response.close()
            sys.stderr.write(f"Medplum rate limit, retrying in {wait:.0f} s\n")
            self._sleep(wait)
            response = self._inner.handle_request(request)
        return response

    def close(self) -> None:
        self._inner.close()


def setup_client(base_url: str, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """HTTP client for one-off setup commands against Medplum (429s are retried)."""
    return httpx.Client(
        base_url=base_url, timeout=30.0, transport=RateLimitRetryTransport(transport)
    )


@dataclass(frozen=True, slots=True)
class BootstrapResult:
    client_id: str
    client_secret: str
    web_client_id: str
    mcp_client_id: str


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _ok(response: httpx.Response, what: str) -> dict[str, Any]:
    if response.status_code >= 400:
        raise BootstrapError(f"{what} failed with HTTP {response.status_code}")
    body: dict[str, Any] = response.json()
    return body


def _login(
    http: httpx.Client, email: str, password: str, challenge: str, **extra: str
) -> dict[str, Any]:
    body = {
        "email": email,
        "password": password,
        "codeChallenge": challenge,
        "codeChallengeMethod": "S256",
        "scope": "openid",
        **extra,
    }
    return _ok(http.post("auth/login", json=body), "admin login")


def _project_code(http: httpx.Client, email: str, password: str, challenge: str) -> str:
    """Authorization code for the FaxToFHIR project, creating the project if needed.

    A login with several memberships lists them; with one it signs straight into
    it (the super admin project), which means ours does not exist yet.
    """
    login = _login(http, email, password, challenge)
    for membership in login.get("memberships") or ():
        if (membership.get("project") or {}).get("display") == PROJECT_NAME:
            profile = _ok(
                http.post(
                    "auth/profile", json={"login": login["login"], "profile": membership["id"]}
                ),
                "project selection",
            )
            return str(profile["code"])
    fresh = _login(http, email, password, challenge, projectId="new")
    created = _ok(
        http.post("auth/newproject", json={"login": fresh["login"], "projectName": PROJECT_NAME}),
        "project creation",
    )
    return str(created["code"])


def project_admin_session(
    http: httpx.Client, email: str, password: str
) -> tuple[dict[str, str], str]:
    """Sign in as the admin of the FaxToFHIR project (creating it if needed).

    Returns the bearer header and the project id.
    """
    verifier, challenge = _pkce()
    code = _project_code(http, email, password, challenge)
    token = _ok(
        http.post(
            "oauth2/token",
            data={"grant_type": "authorization_code", "code": code, "code_verifier": verifier},
        ),
        "token exchange",
    )
    auth = {"Authorization": f"Bearer {token['access_token']}"}
    return auth, str(token["project"]["reference"]).removeprefix("Project/")


def web_redirect_uri(web_base_url: str) -> str:
    """The staff sign-in callback for a web app base URL (http or https only)."""
    parsed = urlparse(web_base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise BootstrapError("web base URL must be an absolute http or https URL")
    return web_base_url.rstrip("/") + "/auth/callback"


def bootstrap(
    base_url: str,
    *,
    email: str,
    password: str,
    redirect_uri: str = WEB_REDIRECT_URI,
    mcp_redirect_uri: str = DEFAULT_MCP_REDIRECT_URI,
    transport: httpx.BaseTransport | None = None,
) -> BootstrapResult:
    """Ensure the project, the worker client and the staff clients; return their ids."""
    with setup_client(base_url, transport) as http:
        auth, project_id = project_admin_session(http, email, password)

        worker = _ensure_client(
            http,
            auth,
            project_id,
            {"name": CLIENT_NAME, "description": "FaxToFHIR worker (local, synthetic)"},
        )
        web = _ensure_staff_client(
            http, auth, project_id, WEB_CLIENT_NAME, "FaxToFHIR staff sign-in (PKCE)", redirect_uri
        )
        mcp = _ensure_staff_client(
            http,
            auth,
            project_id,
            MCP_CLIENT_NAME,
            "FaxToFHIR MCP clients, staff sign-in (PKCE)",
            mcp_redirect_uri,
        )
        return BootstrapResult(
            str(worker["id"]), str(worker["secret"]), str(web["id"]), str(mcp["id"])
        )


def _ensure_staff_client(
    http: httpx.Client,
    auth: Mapping[str, str],
    project_id: str,
    name: str,
    description: str,
    redirect_uri: str,
) -> dict[str, Any]:
    """A public PKCE client with short staff tokens, moved to ``redirect_uri`` if needed."""
    client = _ensure_client(
        http,
        auth,
        project_id,
        {"name": name, "description": description, "redirectUri": redirect_uri},
    )
    wanted = {
        "accessTokenLifetime": STAFF_TOKEN_LIFETIME,
        "pkceOptional": False,
        "redirectUri": redirect_uri,
    }
    if any(client.get(key) != value for key, value in wanted.items()):
        client = {**client, **wanted}
        _ok(
            http.put(
                f"fhir/R4/ClientApplication/{client['id']}",
                json=client,
                headers={**auth, "Content-Type": "application/fhir+json"},
            ),
            f"{name} client update",
        )
    return client


def _ensure_client(
    http: httpx.Client, auth: Mapping[str, str], project_id: str, spec: Mapping[str, str]
) -> dict[str, Any]:
    found = _ok(
        http.get("fhir/R4/ClientApplication", params={"name:exact": spec["name"]}, headers=auth),
        "client lookup",
    )
    for entry in found.get("entry") or ():
        if entry["resource"].get("secret"):
            return dict(entry["resource"])
    return _ok(
        http.post(f"admin/projects/{project_id}/client", json=dict(spec), headers=auth),
        "client creation",
    )


def ensure_web_session_secret(path: Path) -> bool:
    """Create the web session cookie key once; keep it on later runs (sessions survive)."""
    if path.is_file() and "FAXFHIR_WEB_SESSION_SECRET=" in path.read_text(encoding="utf-8"):
        return False
    write_env_file(path, {"FAXFHIR_WEB_SESSION_SECRET": secrets.token_urlsafe(48)})
    return True


def ensure_mcp_approval_secret(path: Path) -> bool:
    """Create the MCP approval token key once; keep it so open approvals stay valid."""
    if path.is_file() and "FAXFHIR_MCP_APPROVAL_SECRET=" in path.read_text(encoding="utf-8"):
        return False
    write_env_file(path, {"FAXFHIR_MCP_APPROVAL_SECRET": secrets.token_urlsafe(48)})
    return True


def write_env_file(path: Path, values: Mapping[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f"{k}={v}\n" for k, v in values.items())
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write("# Written by faxfhir-medplum-bootstrap. Local only, never commit.\n")
        handle.write(body)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-url", default="http://localhost:8103/")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--web-base-url",
        default=os.environ.get("FAXFHIR_WEB_BASE_URL", DEFAULT_WEB_BASE_URL),
        help="public URL of the review app; its /auth/callback is the sign-in redirect",
    )
    parser.add_argument(
        "--mcp-redirect-uri",
        default=os.environ.get("FAXFHIR_MCP_REDIRECT_URI", DEFAULT_MCP_REDIRECT_URI),
        help="OAuth callback of the MCP client staff sign in with",
    )
    parser.add_argument("--allow-remote", action="store_true")
    args = parser.parse_args(argv)

    host = urlparse(args.base_url).hostname or ""
    if host not in LOCAL_HOSTS and not args.allow_remote:
        sys.stderr.write(f"refusing non-local Medplum host {host!r} (use --allow-remote)\n")
        return 2
    try:
        result = bootstrap(
            args.base_url if args.base_url.endswith("/") else args.base_url + "/",
            email=os.environ.get("MEDPLUM_ADMIN_EMAIL", DEFAULT_ADMIN_EMAIL),
            password=os.environ.get("MEDPLUM_ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD),
            redirect_uri=web_redirect_uri(args.web_base_url),
            mcp_redirect_uri=args.mcp_redirect_uri,
        )
    except (BootstrapError, httpx.HTTPError) as exc:
        sys.stderr.write(f"bootstrap failed: {exc}\n")
        return 1
    write_env_file(
        args.output,
        {
            "FAXFHIR_MEDPLUM_CLIENT_ID": result.client_id,
            "FAXFHIR_MEDPLUM_CLIENT_SECRET": result.client_secret,
        },
    )
    auth_output = args.output.with_name(AUTH_OUTPUT_NAME)
    write_env_file(
        auth_output,
        {"FAXFHIR_AUTH_CLIENT_IDS": f"{result.web_client_id},{result.mcp_client_id}"},
    )
    ensure_web_session_secret(args.output.with_name(WEB_OUTPUT_NAME))
    ensure_mcp_approval_secret(args.output.with_name(MCP_OUTPUT_NAME))
    sys.stdout.write(
        f"Medplum worker client {result.client_id}, web client {result.web_client_id} and"
        f" MCP client {result.mcp_client_id} ready; written to {args.output} and {auth_output}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
