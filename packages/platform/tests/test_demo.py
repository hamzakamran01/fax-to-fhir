"""Demo setup: demo staff invites, role grants and the admin password rotation."""

from __future__ import annotations

import json

import httpx
import pytest
from sqlalchemy.orm import Session

from faxfhir_core.rbac import Role
from faxfhir_platform import demo
from faxfhir_platform.staff import role_of

AUTH = {"Authorization": "Bearer t"}


class FakeProject:
    """Medplum's membership search and invite endpoints for one project."""

    def __init__(self, members: dict[str, str] | None = None) -> None:
        self.members = dict(members or {})
        self.invites: list[dict[str, object]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/fhir/R4/ProjectMembership":
            entries = [
                {
                    "resource": {
                        "user": {"display": e},
                        "profile": {"reference": f"Practitioner/{p}"},
                    }
                }
                for e, p in self.members.items()
            ]
            return httpx.Response(200, json={"resourceType": "Bundle", "entry": entries})
        if request.url.path == "/admin/projects/p1/invite":
            body = json.loads(request.content)
            if body["email"] in self.members:
                return httpx.Response(409, json={"resourceType": "OperationOutcome"})
            self.invites.append(body)
            pid = f"pr{len(self.members) + 1}"
            self.members[body["email"]] = pid
            return httpx.Response(
                200,
                json={
                    "resourceType": "ProjectMembership",
                    "profile": {"reference": f"Practitioner/{pid}"},
                },
            )
        return httpx.Response(404)


def client(handler: httpx.MockTransport | FakeProject) -> httpx.Client:
    transport = (
        handler if isinstance(handler, httpx.MockTransport) else httpx.MockTransport(handler)
    )
    return httpx.Client(base_url="http://medplum.test/", transport=transport)


def test_demo_staff_are_invited_once_and_found_afterwards() -> None:
    fake = FakeProject({"other@example.com": "x9"})
    with client(fake) as http:
        first = demo.ensure_demo_staff(http, AUTH, "p1", "a-long-demo-password")
        again = demo.ensure_demo_staff(http, AUTH, "p1", "a-long-demo-password")
    assert first == again
    assert set(first) == {s.email for s in demo.DEMO_STAFF}
    assert len(fake.invites) == len(demo.DEMO_STAFF)
    assert all(
        i["sendEmail"] is False and i["resourceType"] == "Practitioner" for i in fake.invites
    )


def test_existing_member_is_matched_by_email_case_insensitively() -> None:
    fake = FakeProject({"Demo.Coordinator@example.com": "c7"})
    fake.members = {k.lower(): v for k, v in fake.members.items()}
    with client(fake) as http:
        ids = demo.ensure_demo_staff(http, AUTH, "p1", "a-long-demo-password")
    assert ids["demo.coordinator@example.com"] == "c7"
    assert [i["email"] for i in fake.invites] == ["demo.supervisor@example.com"]


def test_invite_without_a_practitioner_is_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/invite"):
            return httpx.Response(200, json={"resourceType": "ProjectMembership"})
        return httpx.Response(200, json={"resourceType": "Bundle"})

    with client(httpx.MockTransport(handler)) as http, pytest.raises(demo.BootstrapError):
        demo.ensure_demo_staff(http, AUTH, "p1", "a-long-demo-password")


def test_admin_password_change_signs_in_with_the_old_password() -> None:
    seen: list[tuple[str, dict[str, object]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if path.startswith("/auth/") else {}
        seen.append((path, body))
        if path == "/auth/login":
            return httpx.Response(200, json={"login": "L", "memberships": [{"id": "m0"}]})
        if path == "/auth/profile":
            return httpx.Response(200, json={"code": "c"})
        if path == "/oauth2/token":
            return httpx.Response(200, json={"access_token": "tok"})
        if path == "/auth/changepassword":
            assert request.headers["authorization"] == "Bearer tok"
            return httpx.Response(200, json={"resourceType": "OperationOutcome"})
        return httpx.Response(404)

    with client(httpx.MockTransport(handler)) as http:
        demo.change_admin_password(http, "admin@example.com", "old-pass", "new-strong-pass-1234")
    paths = [p for p, _ in seen]
    assert paths == ["/auth/login", "/auth/profile", "/oauth2/token", "/auth/changepassword"]
    assert seen[0][1]["password"] == "old-pass"
    assert seen[-1][1] == {"oldPassword": "old-pass", "newPassword": "new-strong-pass-1234"}


@pytest.mark.parametrize("new", ["", "short", "medplum_admin"])
def test_secure_admin_refuses_weak_passwords(
    new: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MEDPLUM_ADMIN_NEW_PASSWORD", new)
    assert demo.main(["secure-admin"]) == 2
    assert "at least" in capsys.readouterr().err


def test_staff_command_needs_a_demo_password(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FAXFHIR_DEMO_PASSWORD", "short")
    assert demo.main(["staff"]) == 2
    assert "FAXFHIR_DEMO_PASSWORD" in capsys.readouterr().err


def test_secure_admin_never_prints_the_password(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "a-brand-new-admin-secret-77"
    monkeypatch.setenv("MEDPLUM_ADMIN_NEW_PASSWORD", secret)
    transport = httpx.MockTransport(lambda _: httpx.Response(400))
    assert demo.main(["secure-admin"], transport=transport) == 1
    out = capsys.readouterr()
    assert secret not in out.out + out.err


@pytest.mark.integration
def test_demo_roles_are_granted_once(db_session: Session) -> None:
    ids = {s.email: f"demo-{s.role.value}" for s in demo.DEMO_STAFF}
    assert demo.grant_demo_roles(db_session, ids) == len(demo.DEMO_STAFF)
    assert demo.grant_demo_roles(db_session, ids) == 0
    assert role_of(db_session, "demo-coordinator") is Role.COORDINATOR
    assert role_of(db_session, "demo-supervisor") is Role.SUPERVISOR
