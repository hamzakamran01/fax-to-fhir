"""Roles and permissions for staff (docs/SECURITY.md section 3). Pure data, no I/O.

Identity comes from Medplum (a staff member is a ``Practitioner``); the role is
held in the application database and checked here. Routes ask for a
:class:`Permission`, never for a role, so the mapping below is the single place
that says who may do what.

Separation of duties: ``admin`` manages configuration and staff but does not
review or approve referrals. A person who needs both holds two accounts, so an
approval in Provenance always names a reviewing role.
"""

from __future__ import annotations

from enum import StrEnum
from types import MappingProxyType


class Role(StrEnum):
    COORDINATOR = "coordinator"
    SUPERVISOR = "supervisor"
    ADMIN = "admin"


class Permission(StrEnum):
    QUEUE_VIEW = "queue:view"
    DOCUMENT_UPLOAD = "document:upload"
    DOCUMENT_REVIEW = "document:review"
    """Open a document, see extracted values and evidence, edit fields."""
    DOCUMENT_APPROVE = "document:approve"
    DOCUMENT_REJECT = "document:reject"
    DOCUMENT_REASSIGN = "document:reassign"
    OUTREACH_REQUEST = "outreach:request"
    """Approve a missing-information request to the referring office (F13)."""
    PATIENT_CONFIRM = "patient:confirm"
    """Approve an SMS confirmation to the patient of an approved referral (F19)."""
    WRITES_PAUSE = "writes:pause"
    """Kill switch (F10)."""
    PIPELINE_REPLAY = "pipeline:replay"
    """See documents stuck after their last retry and run the failed stage again (R4)."""
    AUDIT_VIEW = "audit:view"
    METRICS_VIEW = "metrics:view"
    """Pipeline latency, cost per referral and write latency (F12). Counts and money only."""
    CONFIG_EDIT = "config:edit"
    STAFF_MANAGE = "staff:manage"


_COORDINATOR = frozenset(
    {
        Permission.QUEUE_VIEW,
        Permission.DOCUMENT_UPLOAD,
        Permission.DOCUMENT_REVIEW,
        Permission.DOCUMENT_APPROVE,
        Permission.DOCUMENT_REJECT,
        Permission.OUTREACH_REQUEST,
        Permission.PATIENT_CONFIRM,
    }
)

ROLE_PERMISSIONS: MappingProxyType[Role, frozenset[Permission]] = MappingProxyType(
    {
        Role.COORDINATOR: _COORDINATOR,
        Role.SUPERVISOR: _COORDINATOR
        | {
            Permission.DOCUMENT_REASSIGN,
            Permission.WRITES_PAUSE,
            Permission.PIPELINE_REPLAY,
            Permission.AUDIT_VIEW,
            Permission.METRICS_VIEW,
        },
        Role.ADMIN: frozenset(
            {
                Permission.CONFIG_EDIT,
                Permission.STAFF_MANAGE,
                Permission.AUDIT_VIEW,
                Permission.METRICS_VIEW,
            }
        ),
    }
)


def permissions_for(role: Role | None) -> frozenset[Permission]:
    return ROLE_PERMISSIONS.get(role, frozenset()) if role is not None else frozenset()


def has_permission(role: Role | None, permission: Permission) -> bool:
    return permission in permissions_for(role)
