"""Bootstrap a local Medplum for FaxToFHIR: one project, one client application.

``faxfhir-medplum-bootstrap`` (or ``just medplum-bootstrap``):

1. signs in as the local Medplum super admin (Medplum's documented dev defaults,
   overridable with ``MEDPLUM_ADMIN_EMAIL`` and ``MEDPLUM_ADMIN_PASSWORD``);
2. finds or creates the project ``FaxToFHIR EHR (local)``, so the clinic's synthetic
   records never mix with Medplum's super admin project;
3. finds or creates the client application ``faxfhir-worker`` in it;
4. writes its credentials to ``infra/.env.medplum`` (gitignored, mode 0600), which
   compose loads for the worker. The secret is never printed.

Idempotent: running it again reuses the project and client. It refuses any
server that is not on localhost unless ``--allow-remote`` is given.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import secrets
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

PROJECT_NAME = "FaxToFHIR EHR (local)"
CLIENT_NAME = "faxfhir-worker"
DEFAULT_ADMIN_EMAIL = "admin@example.com"
DEFAULT_ADMIN_PASSWORD = "medplum_admin"  # noqa: S105  Medplum's public local-dev default
DEFAULT_OUTPUT = Path("infra/.env.medplum")
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "medplum-server"})


class BootstrapError(RuntimeError):
    pass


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


def bootstrap(
    base_url: str, *, email: str, password: str, transport: httpx.BaseTransport | None = None
) -> tuple[str, str]:
    """Return ``(client_id, client_secret)`` for the worker's client application."""
    verifier, challenge = _pkce()
    with httpx.Client(base_url=base_url, timeout=30.0, transport=transport) as http:
        code = _project_code(http, email, password, challenge)
        token = _ok(
            http.post(
                "oauth2/token",
                data={"grant_type": "authorization_code", "code": code, "code_verifier": verifier},
            ),
            "token exchange",
        )
        auth = {"Authorization": f"Bearer {token['access_token']}"}
        project_id = str(token["project"]["reference"]).removeprefix("Project/")

        found = _ok(
            http.get("fhir/R4/ClientApplication", params={"name:exact": CLIENT_NAME}, headers=auth),
            "client lookup",
        )
        for entry in found.get("entry") or ():
            client = entry["resource"]
            if client.get("secret"):
                return str(client["id"]), str(client["secret"])
        client = _ok(
            http.post(
                f"admin/projects/{project_id}/client",
                json={"name": CLIENT_NAME, "description": "FaxToFHIR worker (local, synthetic)"},
                headers=auth,
            ),
            "client creation",
        )
        return str(client["id"]), str(client["secret"])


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
    parser.add_argument("--allow-remote", action="store_true")
    args = parser.parse_args(argv)

    host = urlparse(args.base_url).hostname or ""
    if host not in LOCAL_HOSTS and not args.allow_remote:
        sys.stderr.write(f"refusing non-local Medplum host {host!r} (use --allow-remote)\n")
        return 2
    try:
        client_id, client_secret = bootstrap(
            args.base_url if args.base_url.endswith("/") else args.base_url + "/",
            email=os.environ.get("MEDPLUM_ADMIN_EMAIL", DEFAULT_ADMIN_EMAIL),
            password=os.environ.get("MEDPLUM_ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD),
        )
    except (BootstrapError, httpx.HTTPError) as exc:
        sys.stderr.write(f"bootstrap failed: {exc}\n")
        return 1
    write_env_file(
        args.output,
        {"FAXFHIR_MEDPLUM_CLIENT_ID": client_id, "FAXFHIR_MEDPLUM_CLIENT_SECRET": client_secret},
    )
    sys.stdout.write(f"Medplum client {client_id} ready; credentials written to {args.output}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
