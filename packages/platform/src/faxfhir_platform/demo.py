"""Public demo setup (PLAN 3.9): demo staff accounts and a non-default Medplum admin.

``faxfhir-demo staff`` makes sure the demo staff exist in the FaxToFHIR Medplum
project (one coordinator, one supervisor) and holds their roles in the audited
staff table. Identities are synthetic (``example.com``); the shared demo password
comes from ``FAXFHIR_DEMO_PASSWORD`` and is never printed or logged. Idempotent:
an existing member is found, not invited again.

``faxfhir-demo secure-admin`` makes ``MEDPLUM_ADMIN_PASSWORD`` the super admin
password, replacing Medplum's public default once (idempotent). A public deploy
runs it before Caddy opens any port; later commands sign in with that password.

Both run where the Medplum API and the app database are reachable: the
``demo-admin`` tools container of the demo overlay (``just demo-init``), or the
local api container (``just demo-staff``, ``just demo-secure-admin``).
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy.orm import Session

from faxfhir_core.rbac import Role
from faxfhir_platform.fhir.bootstrap import (
    DEFAULT_ADMIN_EMAIL,
    DEFAULT_ADMIN_PASSWORD,
    BootstrapError,
    _ok,
    _pkce,
    project_admin_session,
)
from faxfhir_platform.staff import grant_role

CLI_ACTOR = "cli:faxfhir-demo"
MIN_PASSWORD_LENGTH = 16
NL = "\n"


@dataclass(frozen=True, slots=True)
class DemoStaff:
    email: str
    first_name: str
    last_name: str
    role: Role


DEMO_STAFF: tuple[DemoStaff, ...] = (
    DemoStaff("demo.coordinator@example.com", "Dana", "Demo-Coordinator", Role.COORDINATOR),
    DemoStaff("demo.supervisor@example.com", "Sam", "Demo-Supervisor", Role.SUPERVISOR),
)


def _members_by_email(http: httpx.Client, auth: Mapping[str, str]) -> dict[str, str]:
    """Email to Practitioner id for every practitioner member of the project."""
    found = _ok(
        http.get(
            "fhir/R4/ProjectMembership",
            params={"profile-type": "Practitioner", "_count": "1000"},
            headers=auth,
        ),
        "membership lookup",
    )
    members: dict[str, str] = {}
    for entry in found.get("entry") or ():
        resource: dict[str, Any] = entry["resource"]
        email = str((resource.get("user") or {}).get("display") or "").lower()
        reference = str((resource.get("profile") or {}).get("reference") or "")
        if email and reference.startswith("Practitioner/"):
            members[email] = reference.removeprefix("Practitioner/")
    return members


def ensure_demo_staff(
    http: httpx.Client,
    auth: Mapping[str, str],
    project_id: str,
    password: str,
    staff: tuple[DemoStaff, ...] = DEMO_STAFF,
) -> dict[str, str]:
    """Invite each demo user unless already a member; return email to Practitioner id."""
    members = _members_by_email(http, auth)
    result: dict[str, str] = {}
    for person in staff:
        existing = members.get(person.email)
        if existing is None:
            created = _ok(
                http.post(
                    f"admin/projects/{project_id}/invite",
                    json={
                        "resourceType": "Practitioner",
                        "firstName": person.first_name,
                        "lastName": person.last_name,
                        "email": person.email,
                        "password": password,
                        "sendEmail": False,
                    },
                    headers=auth,
                ),
                "demo staff invite",
            )
            reference = str((created.get("profile") or {}).get("reference") or "")
            if not reference.startswith("Practitioner/"):
                raise BootstrapError("demo staff invite returned no Practitioner")
            existing = reference.removeprefix("Practitioner/")
        result[person.email] = existing
    return result


def grant_demo_roles(
    session: Session, ids: Mapping[str, str], staff: tuple[DemoStaff, ...] = DEMO_STAFF
) -> int:
    """Hold each demo user's role; returns how many roles changed."""
    return sum(
        grant_role(session, ids[person.email], person.role, actor=CLI_ACTOR)
        for person in staff
        if person.email in ids
    )


def _admin_token(http: httpx.Client, email: str, password: str) -> str | None:
    """A super admin access token, or None when Medplum refuses the password."""
    verifier, challenge = _pkce()
    response = http.post(
        "auth/login",
        json={
            "email": email,
            "password": password,
            "codeChallenge": challenge,
            "codeChallengeMethod": "S256",
            "scope": "openid",
        },
    )
    if response.status_code in {400, 401}:
        return None
    login = _ok(response, "admin login")
    code = login.get("code")
    if not code:
        memberships = login.get("memberships") or ()
        if not memberships:
            raise BootstrapError("admin login returned no membership")
        code = _ok(
            http.post(
                "auth/profile", json={"login": login["login"], "profile": memberships[0]["id"]}
            ),
            "admin profile selection",
        )["code"]
    token = _ok(
        http.post(
            "oauth2/token",
            data={"grant_type": "authorization_code", "code": code, "code_verifier": verifier},
        ),
        "token exchange",
    )
    return str(token["access_token"])


def change_admin_password(
    http: httpx.Client, email: str, old_password: str, new_password: str
) -> None:
    """Sign in as the super admin with the old password and set the new one."""
    token = _admin_token(http, email, old_password)
    if token is None:
        raise BootstrapError("admin login refused the old password")
    _ok(
        http.post(
            "auth/changepassword",
            json={"oldPassword": old_password, "newPassword": new_password},
            headers={"Authorization": f"Bearer {token}"},
        ),
        "admin password change",
    )


def ensure_admin_password(http: httpx.Client, email: str, password: str) -> bool:
    """Make ``password`` the super admin password; True when it had to be changed.

    Idempotent: when the password already works nothing happens. Otherwise the
    documented default must still work, and it is replaced.
    """
    if _admin_token(http, email, password) is not None:
        return False
    change_admin_password(http, email, DEFAULT_ADMIN_PASSWORD, password)
    return True


def _strong(password: str) -> bool:
    return len(password) >= MIN_PASSWORD_LENGTH and password != DEFAULT_ADMIN_PASSWORD


def main(argv: list[str] | None = None, *, transport: httpx.BaseTransport | None = None) -> int:
    parser = argparse.ArgumentParser(prog="faxfhir-demo", description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--medplum-url",
        default=os.environ.get("FAXFHIR_MEDPLUM_BASE_URL", "http://medplum-server:8103/"),
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("staff", help="create the demo coordinator and supervisor and grant roles")
    sub.add_parser("secure-admin", help="make MEDPLUM_ADMIN_PASSWORD the super admin password")
    args = parser.parse_args(argv)

    base_url = args.medplum_url if args.medplum_url.endswith("/") else args.medplum_url + "/"
    email = os.environ.get("MEDPLUM_ADMIN_EMAIL", DEFAULT_ADMIN_EMAIL)
    admin_password = os.environ.get("MEDPLUM_ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD)

    if args.command == "secure-admin":
        if not _strong(admin_password):
            sys.stderr.write(
                f"MEDPLUM_ADMIN_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters"
                " and not the default" + NL
            )
            return 2
        try:
            with httpx.Client(base_url=base_url, timeout=30.0, transport=transport) as http:
                changed = ensure_admin_password(http, email, admin_password)
        except (BootstrapError, httpx.HTTPError) as exc:
            sys.stderr.write(f"admin password change failed: {exc}" + NL)
            return 1
        sys.stdout.write(
            ("Medplum super admin password changed" if changed else "admin password already set")
            + NL
        )
        return 0

    demo_password = os.environ.get("FAXFHIR_DEMO_PASSWORD", "")
    if len(demo_password) < MIN_PASSWORD_LENGTH:
        sys.stderr.write(
            f"FAXFHIR_DEMO_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters\n"
        )
        return 2
    database_url = os.environ.get("FAXFHIR_DATABASE_URL", "")
    if not database_url:
        sys.stderr.write("FAXFHIR_DATABASE_URL is not set\n")
        return 2
    try:
        with httpx.Client(base_url=base_url, timeout=30.0, transport=transport) as http:
            auth, project_id = project_admin_session(http, email, admin_password)
            ids = ensure_demo_staff(http, auth, project_id, demo_password)
    except (BootstrapError, httpx.HTTPError) as exc:
        sys.stderr.write(f"demo staff setup failed: {exc}\n")
        return 1

    from faxfhir_platform.db.engine import make_engine, make_session_factory, session_scope

    engine = make_engine(database_url, pool_size=1)
    try:
        with session_scope(make_session_factory(engine)) as session:
            roles_changed = grant_demo_roles(session, ids)
    finally:
        engine.dispose()
    for person in DEMO_STAFF:
        sys.stdout.write(f"{person.role.value}\t{person.email}\tPractitioner/{ids[person.email]}\n")
    sys.stdout.write(f"{roles_changed} role(s) changed\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
