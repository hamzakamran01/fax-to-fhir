import pytest

from faxfhir_core.rbac import ROLE_PERMISSIONS, Permission, Role, has_permission, permissions_for


def test_every_role_has_permissions_and_every_permission_is_granted() -> None:
    assert set(ROLE_PERMISSIONS) == set(Role)
    granted = set().union(*ROLE_PERMISSIONS.values())
    assert granted == set(Permission)


def test_supervisor_is_a_superset_of_coordinator() -> None:
    assert permissions_for(Role.COORDINATOR) < permissions_for(Role.SUPERVISOR)


@pytest.mark.parametrize(
    "permission",
    [Permission.DOCUMENT_APPROVE, Permission.DOCUMENT_REVIEW, Permission.QUEUE_VIEW],
)
def test_admin_cannot_review_or_approve(permission: Permission) -> None:
    assert not has_permission(Role.ADMIN, permission)


def test_only_supervisors_pause_writes_reassign_and_replay() -> None:
    for permission in (
        Permission.WRITES_PAUSE,
        Permission.DOCUMENT_REASSIGN,
        Permission.PIPELINE_REPLAY,
    ):
        holders = {r for r in Role if has_permission(r, permission)}
        assert holders == {Role.SUPERVISOR}


def test_no_role_means_no_permission() -> None:
    assert permissions_for(None) == frozenset()
    assert not has_permission(None, Permission.QUEUE_VIEW)
