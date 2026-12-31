"""Integration tests for human workspace membership governance."""

from datetime import UTC, datetime

import pytest

from icm_platform.application.human_workspace_membership import (
    HumanWorkspaceMembershipApplicationService,
)
from icm_platform.domain.identities import (
    Principal,
    PrincipalStatus,
    PrincipalType,
)
from icm_platform.domain.primitives import (
    HumanWorkspaceMembershipId,
    PrincipalId,
    WorkspaceId,
)
from icm_platform.domain.workspaces import (
    HumanWorkspaceMembership,
    HumanWorkspaceMembershipStatus,
    HumanWorkspaceRole,
    Workspace,
    WorkspaceStatus,
)
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories import (
    human_workspace_memberships,
)
from icm_platform.infrastructure.persistence.repositories.identities import (
    SQLiteIdentityRepository,
)
from icm_platform.infrastructure.persistence.repositories.workspaces import (
    SQLiteWorkspaceRepository,
)
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork

CREATED_AT = datetime(2026, 12, 31, tzinfo=UTC)
WORKSPACE_ID = WorkspaceId("workspace-1")
OWNER_ID = PrincipalId("owner-1")
TARGET_ID = PrincipalId("target-1")
OWNER_MEMBERSHIP_ID = HumanWorkspaceMembershipId("membership-owner")
TARGET_MEMBERSHIP_ID = HumanWorkspaceMembershipId("membership-target")
ADMIN_ID = PrincipalId("admin-1")
ADMIN_MEMBERSHIP_ID = HumanWorkspaceMembershipId("membership-admin")
REVOKED_ADMIN_MEMBERSHIP_ID = HumanWorkspaceMembershipId("membership-revoked-admin")


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "membership-application.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repositories(database):
    membership_repository = (
        human_workspace_memberships.SQLiteHumanWorkspaceMembershipRepository(
            database.connection_provider
        )
    )
    return {
        "workspaces": SQLiteWorkspaceRepository(database.connection_provider),
        "memberships": membership_repository,
        "identities": SQLiteIdentityRepository(database.connection_provider),
    }


@pytest.fixture
def service(database, repositories):
    return HumanWorkspaceMembershipApplicationService(
        workspace_repository=repositories["workspaces"],
        membership_repository=repositories["memberships"],
        identity_repository=repositories["identities"],
        unit_of_work=SQLiteUnitOfWork(database),
        membership_id_factory=lambda: TARGET_MEMBERSHIP_ID,
        clock=lambda: CREATED_AT,
    )


@pytest.fixture
def persisted_workspace(database, repositories):
    owner = Principal(
        id=OWNER_ID,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    owner_membership = HumanWorkspaceMembership(
        id=OWNER_MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        principal_id=OWNER_ID,
        role=HumanWorkspaceRole.OWNER,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )
    workspace = Workspace(
        id=WORKSPACE_ID,
        founding_owner_principal_id=OWNER_ID,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(owner)
        repositories["workspaces"].save_workspace(workspace)
        repositories["memberships"].create(owner_membership)


def test_owner_can_add_editor(
    database,
    service,
    repositories,
    persisted_workspace,
):
    target = Principal(
        id=TARGET_ID,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(target)

    membership = service.add_member(
        WORKSPACE_ID,
        OWNER_ID,
        TARGET_ID,
        HumanWorkspaceRole.EDITOR,
    )

    assert membership.id == TARGET_MEMBERSHIP_ID
    assert membership.workspace_id == WORKSPACE_ID
    assert membership.principal_id == TARGET_ID
    assert membership.role is HumanWorkspaceRole.EDITOR

    with SQLiteUnitOfWork(database)():
        restored = repositories["memberships"].get_for_principal(
            WORKSPACE_ID,
            TARGET_ID,
        )

    assert restored == membership


def test_admin_cannot_add_admin(
    database,
    service,
    repositories,
    persisted_workspace,
):
    admin_id = PrincipalId("admin-1")
    target_id = PrincipalId("target-2")
    admin_membership = HumanWorkspaceMembership(
        id=HumanWorkspaceMembershipId("membership-admin"),
        workspace_id=WORKSPACE_ID,
        principal_id=admin_id,
        role=HumanWorkspaceRole.ADMIN,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )
    admin = Principal(
        id=admin_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    target = Principal(
        id=target_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(admin)
        repositories["identities"].save_principal(target)
        repositories["memberships"].create(admin_membership)

    with pytest.raises(PermissionError, match="ADMIN cannot assign"):
        service.add_member(
            WORKSPACE_ID,
            admin_id,
            target_id,
            HumanWorkspaceRole.ADMIN,
        )


def test_cannot_add_existing_active_member(
    database,
    service,
    repositories,
    persisted_workspace,
):
    target = Principal(
        id=TARGET_ID,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    membership = HumanWorkspaceMembership(
        id=TARGET_MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        principal_id=TARGET_ID,
        role=HumanWorkspaceRole.EDITOR,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(target)
        repositories["memberships"].create(membership)

    with pytest.raises(ValueError, match="already an active"):
        service.add_member(
            WORKSPACE_ID,
            OWNER_ID,
            TARGET_ID,
            HumanWorkspaceRole.VIEWER,
        )


def test_owner_can_reactivate_revoked_membership(
    database,
    service,
    repositories,
    persisted_workspace,
):
    target = Principal(
        id=TARGET_ID,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    original_created_at = datetime(2026, 12, 20, tzinfo=UTC)
    revoked = HumanWorkspaceMembership(
        id=TARGET_MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        principal_id=TARGET_ID,
        role=HumanWorkspaceRole.VIEWER,
        status=HumanWorkspaceMembershipStatus.REVOKED,
        created_at=original_created_at,
        updated_at=original_created_at,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(target)
        repositories["memberships"].create(revoked)

    reactivated = service.add_member(
        WORKSPACE_ID,
        OWNER_ID,
        TARGET_ID,
        HumanWorkspaceRole.EDITOR,
    )

    assert reactivated.id == revoked.id
    assert reactivated.created_at == original_created_at
    assert reactivated.updated_at == CREATED_AT
    assert reactivated.role is HumanWorkspaceRole.EDITOR
    assert reactivated.status is HumanWorkspaceMembershipStatus.ACTIVE


def test_owner_cannot_reactivate_founding_owner_with_lower_role(
    database,
    service,
    repositories,
    persisted_workspace,
):
    target = Principal(
        id=TARGET_ID,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    target_membership = HumanWorkspaceMembership(
        id=TARGET_MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        principal_id=TARGET_ID,
        role=HumanWorkspaceRole.OWNER,
        status=HumanWorkspaceMembershipStatus.ACTIVE,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(target)
        repositories["memberships"].create(target_membership)

        founding_membership = repositories["memberships"].get_for_principal(
            WORKSPACE_ID,
            OWNER_ID,
        )
        assert founding_membership is not None

        repositories["memberships"].update(
            founding_membership.model_copy(
                update={"status": HumanWorkspaceMembershipStatus.REVOKED}
            )
        )

    with pytest.raises(
        PermissionError,
        match="founding OWNER must be reactivated as OWNER",
    ):
        service.add_member(
            WORKSPACE_ID,
            TARGET_ID,
            OWNER_ID,
            HumanWorkspaceRole.EDITOR,
        )


@pytest.mark.parametrize(
    ("principal_type", "principal_status", "message"),
    [
        (
            PrincipalType.SERVICE,
            PrincipalStatus.ACTIVE,
            "requires a human principal",
        ),
        (
            PrincipalType.HUMAN,
            PrincipalStatus.DISABLED,
            "Principal is disabled",
        ),
    ],
)
def test_rejects_ineligible_target_principal(
    database,
    service,
    repositories,
    persisted_workspace,
    principal_type,
    principal_status,
    message,
):
    target = Principal(
        id=TARGET_ID,
        type=principal_type,
        status=principal_status,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(target)

    with pytest.raises(ValueError, match=message):
        service.add_member(
            WORKSPACE_ID,
            OWNER_ID,
            TARGET_ID,
            HumanWorkspaceRole.EDITOR,
        )


def test_owner_can_promote_editor_to_admin(
    database,
    service,
    repositories,
    persisted_workspace,
):
    target = Principal(
        id=TARGET_ID,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    membership = HumanWorkspaceMembership(
        id=TARGET_MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        principal_id=TARGET_ID,
        role=HumanWorkspaceRole.EDITOR,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(target)
        repositories["memberships"].create(membership)

    updated = service.change_role(
        WORKSPACE_ID,
        OWNER_ID,
        TARGET_ID,
        HumanWorkspaceRole.ADMIN,
    )

    assert updated.role is HumanWorkspaceRole.ADMIN
    assert updated.id == membership.id
    assert updated.created_at == membership.created_at
    assert updated.updated_at == CREATED_AT

    with SQLiteUnitOfWork(database)():
        persisted = repositories["memberships"].get_for_principal(
            WORKSPACE_ID,
            TARGET_ID,
        )

    assert persisted == updated


def test_admin_cannot_change_admin_membership(
    database,
    service,
    repositories,
    persisted_workspace,
):
    admin_id = PrincipalId("admin-2")
    target_id = PrincipalId("admin-3")

    admin = Principal(
        id=admin_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    target = Principal(
        id=target_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(admin)
        repositories["identities"].save_principal(target)
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=HumanWorkspaceMembershipId("admin-membership-2"),
                workspace_id=WORKSPACE_ID,
                principal_id=admin_id,
                role=HumanWorkspaceRole.ADMIN,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=HumanWorkspaceMembershipId("admin-membership-3"),
                workspace_id=WORKSPACE_ID,
                principal_id=target_id,
                role=HumanWorkspaceRole.ADMIN,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )

    with pytest.raises(PermissionError, match="cannot change OWNER or ADMIN"):
        service.change_role(
            WORKSPACE_ID,
            admin_id,
            target_id,
            HumanWorkspaceRole.VIEWER,
        )


def test_admin_cannot_promote_editor_to_owner(
    database,
    service,
    repositories,
    persisted_workspace,
):
    admin_id = PrincipalId("admin-4")
    admin = Principal(
        id=admin_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    target = Principal(
        id=TARGET_ID,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(admin)
        repositories["identities"].save_principal(target)
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=HumanWorkspaceMembershipId("admin-membership-4"),
                workspace_id=WORKSPACE_ID,
                principal_id=admin_id,
                role=HumanWorkspaceRole.ADMIN,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=TARGET_MEMBERSHIP_ID,
                workspace_id=WORKSPACE_ID,
                principal_id=TARGET_ID,
                role=HumanWorkspaceRole.EDITOR,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )

    with pytest.raises(PermissionError, match="cannot assign OWNER or ADMIN"):
        service.change_role(
            WORKSPACE_ID,
            admin_id,
            TARGET_ID,
            HumanWorkspaceRole.OWNER,
        )


def test_owner_cannot_demote_founding_owner(
    database,
    service,
    repositories,
    persisted_workspace,
):
    second_owner_id = PrincipalId("owner-2")
    second_owner = Principal(
        id=second_owner_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(second_owner)
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=HumanWorkspaceMembershipId("membership-owner-2"),
                workspace_id=WORKSPACE_ID,
                principal_id=second_owner_id,
                role=HumanWorkspaceRole.OWNER,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )

    with pytest.raises(PermissionError, match="founding OWNER cannot be demoted"):
        service.change_role(
            WORKSPACE_ID,
            second_owner_id,
            OWNER_ID,
            HumanWorkspaceRole.ADMIN,
        )


def test_founding_owner_cannot_demote_themselves(
    service,
    persisted_workspace,
):
    with pytest.raises(
        PermissionError,
        match="founding OWNER cannot be demoted",
    ):
        service.change_role(
            WORKSPACE_ID,
            OWNER_ID,
            OWNER_ID,
            HumanWorkspaceRole.EDITOR,
        )


def test_owner_can_revoke_editor(
    database,
    service,
    repositories,
    persisted_workspace,
):
    target = Principal(
        id=TARGET_ID,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    membership = HumanWorkspaceMembership(
        id=TARGET_MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        principal_id=TARGET_ID,
        role=HumanWorkspaceRole.EDITOR,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(target)
        repositories["memberships"].create(membership)

    revoked = service.revoke_member(
        WORKSPACE_ID,
        OWNER_ID,
        TARGET_ID,
    )

    assert revoked.id == membership.id
    assert revoked.created_at == membership.created_at
    assert revoked.status is HumanWorkspaceMembershipStatus.REVOKED
    assert revoked.updated_at == CREATED_AT

    with SQLiteUnitOfWork(database)():
        persisted = repositories["memberships"].get_for_principal(
            WORKSPACE_ID,
            TARGET_ID,
        )

    assert persisted == revoked


def test_last_owner_cannot_revoke_their_own_membership(
    service,
    persisted_workspace,
):
    with pytest.raises(
        ValueError,
        match="retain at least one active OWNER",
    ):
        service.revoke_member(
            WORKSPACE_ID,
            OWNER_ID,
            OWNER_ID,
        )


def test_founding_owner_can_leave_after_another_owner_is_added(
    database,
    service,
    repositories,
    persisted_workspace,
):
    second_owner_id = PrincipalId("owner-5")
    second_owner = Principal(
        id=second_owner_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(second_owner)
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=HumanWorkspaceMembershipId("membership-owner-5"),
                workspace_id=WORKSPACE_ID,
                principal_id=second_owner_id,
                role=HumanWorkspaceRole.OWNER,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )

    revoked = service.revoke_member(
        WORKSPACE_ID,
        OWNER_ID,
        OWNER_ID,
    )

    assert revoked.status is HumanWorkspaceMembershipStatus.REVOKED

    with SQLiteUnitOfWork(database)():
        remaining_owners = repositories["memberships"].list_for_workspace(WORKSPACE_ID)

    assert any(
        membership.principal_id == second_owner_id
        and membership.role is HumanWorkspaceRole.OWNER
        and membership.status is HumanWorkspaceMembershipStatus.ACTIVE
        for membership in remaining_owners
    )


@pytest.mark.parametrize(
    "target_role",
    [HumanWorkspaceRole.ADMIN, HumanWorkspaceRole.OWNER],
)
def test_admin_cannot_revoke_privileged_membership(
    database,
    service,
    repositories,
    persisted_workspace,
    target_role,
):
    admin_id = PrincipalId("admin-6")
    target_id = PrincipalId(f"target-{target_role.value}")

    admin = Principal(
        id=admin_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    target = Principal(
        id=target_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(admin)
        repositories["identities"].save_principal(target)
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=HumanWorkspaceMembershipId("membership-admin-6"),
                workspace_id=WORKSPACE_ID,
                principal_id=admin_id,
                role=HumanWorkspaceRole.ADMIN,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=HumanWorkspaceMembershipId("membership-target-6"),
                workspace_id=WORKSPACE_ID,
                principal_id=target_id,
                role=target_role,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )

    with pytest.raises(
        PermissionError,
        match="ADMIN cannot revoke OWNER or ADMIN memberships",
    ):
        service.revoke_member(
            WORKSPACE_ID,
            admin_id,
            target_id,
        )


def test_owner_cannot_revoke_founding_owner(
    database,
    service,
    repositories,
    persisted_workspace,
):
    second_owner_id = PrincipalId("owner-7")
    second_owner = Principal(
        id=second_owner_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(second_owner)
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=HumanWorkspaceMembershipId("membership-owner-7"),
                workspace_id=WORKSPACE_ID,
                principal_id=second_owner_id,
                role=HumanWorkspaceRole.OWNER,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )

    with pytest.raises(
        PermissionError,
        match="founding OWNER cannot be revoked",
    ):
        service.revoke_member(
            WORKSPACE_ID,
            second_owner_id,
            OWNER_ID,
        )


def test_owner_can_transfer_ownership(
    database,
    service,
    repositories,
    persisted_workspace,
):
    target = Principal(
        id=TARGET_ID,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    membership = HumanWorkspaceMembership(
        id=TARGET_MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        principal_id=TARGET_ID,
        role=HumanWorkspaceRole.EDITOR,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(target)
        repositories["memberships"].create(membership)

    transferred = service.transfer_ownership(
        WORKSPACE_ID,
        OWNER_ID,
        TARGET_ID,
    )

    assert transferred.role is HumanWorkspaceRole.OWNER
    assert transferred.id == membership.id
    assert transferred.created_at == membership.created_at

    with SQLiteUnitOfWork(database)():
        workspace = repositories["workspaces"].get_workspace(WORKSPACE_ID)
        persisted = repositories["memberships"].get_for_principal(
            WORKSPACE_ID,
            TARGET_ID,
        )

    assert workspace is not None
    assert workspace.founding_owner_principal_id == OWNER_ID
    assert persisted == transferred


def test_admin_cannot_transfer_ownership(
    database,
    service,
    repositories,
    persisted_workspace,
):
    admin_id = PrincipalId("admin-transfer")
    target_id = TARGET_ID

    admin = Principal(
        id=admin_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    target = Principal(
        id=target_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(admin)
        repositories["identities"].save_principal(target)
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=HumanWorkspaceMembershipId("membership-admin-transfer"),
                workspace_id=WORKSPACE_ID,
                principal_id=admin_id,
                role=HumanWorkspaceRole.ADMIN,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=TARGET_MEMBERSHIP_ID,
                workspace_id=WORKSPACE_ID,
                principal_id=target_id,
                role=HumanWorkspaceRole.EDITOR,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )

    with pytest.raises(PermissionError, match="OWNER role required"):
        service.transfer_ownership(
            WORKSPACE_ID,
            admin_id,
            target_id,
        )


def test_cannot_transfer_ownership_to_existing_owner(
    database,
    service,
    repositories,
    persisted_workspace,
):
    second_owner_id = PrincipalId("owner-transfer")

    second_owner = Principal(
        id=second_owner_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(second_owner)
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=HumanWorkspaceMembershipId("membership-owner-transfer"),
                workspace_id=WORKSPACE_ID,
                principal_id=second_owner_id,
                role=HumanWorkspaceRole.OWNER,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )

    with pytest.raises(ValueError, match="already an OWNER"):
        service.transfer_ownership(
            WORKSPACE_ID,
            OWNER_ID,
            second_owner_id,
        )


def test_owner_can_archive_and_restore_workspace(
    database,
    service,
    repositories,
    persisted_workspace,
):
    archived = service.archive_workspace(
        WORKSPACE_ID,
        OWNER_ID,
    )

    assert archived.status is WorkspaceStatus.ARCHIVED

    with SQLiteUnitOfWork(database)():
        persisted = repositories["workspaces"].get_workspace(WORKSPACE_ID)

    assert persisted == archived

    restored = service.restore_workspace(
        WORKSPACE_ID,
        OWNER_ID,
    )

    assert restored.status is WorkspaceStatus.ACTIVE

    with SQLiteUnitOfWork(database)():
        persisted = repositories["workspaces"].get_workspace(WORKSPACE_ID)

    assert persisted == restored
    assert restored.founding_owner_principal_id == OWNER_ID


@pytest.mark.parametrize("operation", ["archive", "restore"])
def test_admin_cannot_archive_or_restore_workspace(
    database,
    service,
    repositories,
    persisted_workspace,
    operation,
):
    admin_id = PrincipalId("admin-archive")

    admin = Principal(
        id=admin_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(admin)
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=HumanWorkspaceMembershipId("membership-admin-archive"),
                workspace_id=WORKSPACE_ID,
                principal_id=admin_id,
                role=HumanWorkspaceRole.ADMIN,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )
        if operation == "restore":
            workspace = repositories["workspaces"].get_workspace(WORKSPACE_ID)
            assert workspace is not None
            repositories["workspaces"].save_workspace(
                workspace.model_copy(update={"status": WorkspaceStatus.ARCHIVED})
            )

    with pytest.raises(PermissionError, match="OWNER role required"):
        if operation == "archive":
            service.archive_workspace(WORKSPACE_ID, admin_id)
        else:
            service.restore_workspace(WORKSPACE_ID, admin_id)


def test_cannot_add_member_to_archived_workspace(
    database,
    service,
    repositories,
    persisted_workspace,
):
    target = Principal(
        id=TARGET_ID,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(target)
        workspace = repositories["workspaces"].get_workspace(WORKSPACE_ID)
        assert workspace is not None
        repositories["workspaces"].save_workspace(
            workspace.model_copy(update={"status": WorkspaceStatus.ARCHIVED})
        )

    with pytest.raises(ValueError, match="Workspace is archived"):
        service.add_member(
            WORKSPACE_ID,
            OWNER_ID,
            TARGET_ID,
            HumanWorkspaceRole.EDITOR,
        )


def test_disabled_admin_cannot_add_member(
    database,
    service,
    repositories,
    persisted_workspace,
):
    admin_id = PrincipalId("disabled-admin")
    target_id = PrincipalId("disabled-target")

    admin = Principal(
        id=admin_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    target = Principal(
        id=target_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    admin_membership = HumanWorkspaceMembership(
        id=HumanWorkspaceMembershipId("disabled-admin-membership"),
        workspace_id=WORKSPACE_ID,
        principal_id=admin_id,
        role=HumanWorkspaceRole.ADMIN,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(admin)
        repositories["identities"].save_principal(target)
        repositories["memberships"].create(admin_membership)
        repositories["identities"].update_principal(
            admin.model_copy(update={"status": PrincipalStatus.DISABLED})
        )

    with pytest.raises(ValueError, match="Principal is disabled"):
        service.add_member(
            WORKSPACE_ID,
            admin_id,
            target_id,
            HumanWorkspaceRole.EDITOR,
        )


def test_disabled_owner_does_not_satisfy_last_owner_invariant(
    database,
    service,
    repositories,
    persisted_workspace,
):
    second_owner_id = PrincipalId("second-owner")
    second_owner = Principal(
        id=second_owner_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    second_membership = HumanWorkspaceMembership(
        id=HumanWorkspaceMembershipId("second-owner-membership"),
        workspace_id=WORKSPACE_ID,
        principal_id=second_owner_id,
        role=HumanWorkspaceRole.OWNER,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(second_owner)
        repositories["memberships"].create(second_membership)
        repositories["identities"].update_principal(
            Principal(
                id=OWNER_ID,
                type=PrincipalType.HUMAN,
                status=PrincipalStatus.DISABLED,
                created_at=CREATED_AT,
            )
        )

    with pytest.raises(ValueError, match="at least one active OWNER"):
        service.revoke_member(
            WORKSPACE_ID,
            second_owner_id,
            second_owner_id,
        )


def test_cannot_transfer_ownership_to_disabled_principal(
    database,
    service,
    repositories,
    persisted_workspace,
):
    target = Principal(
        id=TARGET_ID,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.DISABLED,
        created_at=CREATED_AT,
    )
    membership = HumanWorkspaceMembership(
        id=TARGET_MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        principal_id=TARGET_ID,
        role=HumanWorkspaceRole.EDITOR,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(target)
        repositories["memberships"].create(membership)

    with pytest.raises(ValueError, match="Principal is disabled"):
        service.transfer_ownership(
            WORKSPACE_ID,
            OWNER_ID,
            TARGET_ID,
        )


def test_cannot_promote_disabled_principal_to_owner(
    database,
    service,
    repositories,
    persisted_workspace,
):
    target = Principal(
        id=TARGET_ID,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.DISABLED,
        created_at=CREATED_AT,
    )
    membership = HumanWorkspaceMembership(
        id=TARGET_MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        principal_id=TARGET_ID,
        role=HumanWorkspaceRole.EDITOR,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(target)
        repositories["memberships"].create(membership)

    with pytest.raises(ValueError, match="Principal is disabled"):
        service.change_role(
            WORKSPACE_ID,
            OWNER_ID,
            TARGET_ID,
            HumanWorkspaceRole.OWNER,
        )


def test_admin_cannot_reactivate_revoked_admin_as_editor(
    database,
    service,
    repositories,
):
    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(
            Principal(
                id=OWNER_ID,
                type=PrincipalType.HUMAN,
                status=PrincipalStatus.ACTIVE,
                created_at=CREATED_AT,
            )
        )
        repositories["identities"].save_principal(
            Principal(
                id=ADMIN_ID,
                type=PrincipalType.HUMAN,
                status=PrincipalStatus.ACTIVE,
                created_at=CREATED_AT,
            )
        )
        repositories["identities"].save_principal(
            Principal(
                id=TARGET_ID,
                type=PrincipalType.HUMAN,
                status=PrincipalStatus.ACTIVE,
                created_at=CREATED_AT,
            )
        )

        repositories["workspaces"].save_workspace(
            Workspace(
                id=WORKSPACE_ID,
                founding_owner_principal_id=OWNER_ID,
                created_at=CREATED_AT,
                status=WorkspaceStatus.ACTIVE,
            )
        )

        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=OWNER_MEMBERSHIP_ID,
                workspace_id=WORKSPACE_ID,
                principal_id=OWNER_ID,
                role=HumanWorkspaceRole.OWNER,
                status=HumanWorkspaceMembershipStatus.ACTIVE,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=ADMIN_MEMBERSHIP_ID,
                workspace_id=WORKSPACE_ID,
                principal_id=ADMIN_ID,
                role=HumanWorkspaceRole.ADMIN,
                status=HumanWorkspaceMembershipStatus.ACTIVE,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )
        repositories["memberships"].create(
            HumanWorkspaceMembership(
                id=REVOKED_ADMIN_MEMBERSHIP_ID,
                workspace_id=WORKSPACE_ID,
                principal_id=TARGET_ID,
                role=HumanWorkspaceRole.ADMIN,
                status=HumanWorkspaceMembershipStatus.REVOKED,
                created_at=CREATED_AT,
                updated_at=CREATED_AT,
            )
        )

    with pytest.raises(
        PermissionError,
        match="ADMIN cannot reactivate revoked OWNER or ADMIN memberships",
    ):
        service.add_member(
            WORKSPACE_ID,
            ADMIN_ID,
            TARGET_ID,
            HumanWorkspaceRole.EDITOR,
        )

    with SQLiteUnitOfWork(database)():
        membership = repositories["memberships"].get_for_principal(
            WORKSPACE_ID,
            TARGET_ID,
        )

        assert membership is not None
        assert membership.role is HumanWorkspaceRole.ADMIN
        assert membership.status is HumanWorkspaceMembershipStatus.REVOKED
