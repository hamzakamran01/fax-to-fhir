"""Staff role assignments (RBAC, task 3.1), audited in the hash chain.

Identity is Medplum's (a ``Practitioner``); this module only says which role a
practitioner holds. Every grant, change and revocation is an audit event naming
who made it. Practitioner ids are staff identifiers, not patient data.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from faxfhir_core.rbac import Role
from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.models import StaffRole

_FHIR_ID = re.compile(r"^[A-Za-z0-9\-.]{1,64}$")


class InvalidPractitionerIdError(ValueError):
    pass


def _check_id(practitioner_id: str) -> str:
    bare = practitioner_id.removeprefix("Practitioner/")
    if not _FHIR_ID.fullmatch(bare):
        raise InvalidPractitionerIdError("not a FHIR id")
    return bare


def role_of(session: Session, practitioner_id: str) -> Role | None:
    bare = _check_id(practitioner_id)
    value = session.execute(
        select(StaffRole.role).where(StaffRole.practitioner_id == bare)
    ).scalar_one_or_none()
    return Role(value) if value is not None else None


def grant_role(session: Session, practitioner_id: str, role: Role, *, actor: str) -> bool:
    """Set the role (insert or change). Returns False when it was already that role."""
    bare = _check_id(practitioner_id)
    current = role_of(session, bare)
    if current is role:
        return False
    stmt = insert(StaffRole).values(practitioner_id=bare, role=role.value, granted_by=actor)
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=["practitioner_id"],
            set_={"role": role.value, "granted_by": actor, "granted_at": stmt.excluded.granted_at},
        )
    )
    record_event(
        session,
        actor=actor,
        action="staff.role_granted",
        object_ref=object_ref("Practitioner", bare),
        detail={"role": role.value, "from_state": current.value if current else None},
    )
    return True


def revoke_role(session: Session, practitioner_id: str, *, actor: str) -> bool:
    bare = _check_id(practitioner_id)
    current = role_of(session, bare)
    if current is None:
        return False
    session.execute(delete(StaffRole).where(StaffRole.practitioner_id == bare))
    record_event(
        session,
        actor=actor,
        action="staff.role_revoked",
        object_ref=object_ref("Practitioner", bare),
        detail={"role": current.value},
    )
    return True


def list_roles(session: Session) -> list[tuple[str, Role]]:
    rows = session.execute(
        select(StaffRole.practitioner_id, StaffRole.role).order_by(StaffRole.practitioner_id)
    ).all()
    return [(pid, Role(role)) for pid, role in rows]


CLI_ACTOR = "cli:faxfhir-staff"


def main(argv: list[str] | None = None) -> int:
    """``faxfhir-staff grant <practitioner-id> <role> | revoke <practitioner-id> | list``."""
    parser = argparse.ArgumentParser(prog="faxfhir-staff", description="Manage staff roles.")
    sub = parser.add_subparsers(dest="command", required=True)
    grant = sub.add_parser("grant", help="set a practitioner's role")
    grant.add_argument("practitioner_id")
    grant.add_argument("role", choices=[r.value for r in Role])
    revoke = sub.add_parser("revoke", help="remove a practitioner's role")
    revoke.add_argument("practitioner_id")
    sub.add_parser("list", help="list practitioners and roles")
    args = parser.parse_args(argv)

    url = os.environ.get("FAXFHIR_DATABASE_URL", "")
    if not url:
        sys.stderr.write("FAXFHIR_DATABASE_URL is not set\n")
        return 2

    from faxfhir_platform.db.engine import make_engine, make_session_factory, session_scope

    engine = make_engine(url, pool_size=1)
    try:
        with session_scope(make_session_factory(engine)) as session:
            if args.command == "list":
                for pid, role in list_roles(session):
                    sys.stdout.write(f"Practitioner/{pid}\t{role.value}\n")
                return 0
            try:
                if args.command == "grant":
                    changed = grant_role(
                        session, args.practitioner_id, Role(args.role), actor=CLI_ACTOR
                    )
                else:
                    changed = revoke_role(session, args.practitioner_id, actor=CLI_ACTOR)
            except InvalidPractitionerIdError:
                sys.stderr.write("not a valid Practitioner id\n")
                return 2
    finally:
        engine.dispose()
    sys.stdout.write(("updated" if changed else "no change") + "\n")
    return 0
