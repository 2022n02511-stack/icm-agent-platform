"""Integration tests for principal lifecycle governance."""

from datetime import UTC, datetime

import pytest

from icm_platform.application.principal_lifecycle import (
    PrincipalLifecycleApplicationService,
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
OWNER_ID = PrincipalId("owner-1")
SECOND_OWNER_ID = PrincipalId("owner-2")
MEMBER_ID = PrincipalId("member-1")
WORKSPACE_ID = WorkspaceId("workspace-1")
SECOND_WORKSPACE_ID = WorkspaceId("workspace-2")


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "principal-lifecycle.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repositories(database):
    return {
        "identities": SQLiteIdentityRepository(database.connection_provider),
        "memberships": (
            human_workspace_memberships.SQLiteHumanWorkspaceMembershipRepository(
                database.connection_provider
            )
        ),
        "workspaces": SQLiteWorkspaceRepository(database.connection_provider),
    }


@pytest.fixture
def service(database, repositories):
    return PrincipalLifecycleApplicationService(
        identity_repository=repositories["identities"],
        membership_repository=repositories["memberships"],
        workspace_repository=repositories["workspaces"],
        unit_of_work=SQLiteUnitOfWork(database),
    )


def make_principal(principal_id: PrincipalId) -> Principal:
    return Principal(
        id=principal_id,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )


def make_workspace(
    workspace_id: WorkspaceId,
    founder_id: PrincipalId,
    status: WorkspaceStatus = WorkspaceStatus.ACTIVE,
) -> Workspace:
    return Workspace(
        id=workspace_id,
        founding_owner_principal_id=founder_id,
        created_at=CREATED_AT,
        status=status,
    )


def make_membership(
    membership_id: str,
    workspace_id: WorkspaceId,
    principal_id: PrincipalId,
    role: HumanWorkspaceRole,
    status: HumanWorkspaceMembershipStatus = (HumanWorkspaceMembershipStatus.ACTIVE),
) -> HumanWorkspaceMembership:
    return HumanWorkspaceMembership(
        id=HumanWorkspaceMembershipId(membership_id),
        workspace_id=workspace_id,
        principal_id=principal_id,
        role=role,
        status=status,
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )


def seed(
    database,
    repositories,
    principals: tuple[Principal, ...],
    workspaces: tuple[Workspace, ...],
    memberships: tuple[HumanWorkspaceMembership, ...],
):
    with SQLiteUnitOfWork(database)(write=True):
        for principal in principals:
            repositories["identities"].save_principal(principal)
        workspace_repository = SQLiteWorkspaceRepository(database.connection_provider)
        for workspace in workspaces:
            workspace_repository.save_workspace(workspace)
        for membership in memberships:
            repositories["memberships"].create(membership)


def test_disables_principal_without_owner_memberships(
    database,
    repositories,
    service,
):
    principal = make_principal(MEMBER_ID)
    seed(database, repositories, (principal,), (), ())

    disabled = service.disable(MEMBER_ID)

    assert disabled.status is PrincipalStatus.DISABLED

    with SQLiteUnitOfWork(database)():
        assert repositories["identities"].get_principal(MEMBER_ID) == disabled


def test_rejects_disabling_last_active_owner(
    database,
    repositories,
    service,
):
    owner = make_principal(OWNER_ID)
    workspace = make_workspace(WORKSPACE_ID, OWNER_ID)
    membership = make_membership(
        "owner-membership",
        WORKSPACE_ID,
        OWNER_ID,
        HumanWorkspaceRole.OWNER,
    )
    seed(database, repositories, (owner,), (workspace,), (membership,))

    with pytest.raises(
        ValueError,
        match="Founding OWNER must leave the workspace before being disabled",
    ):
        service.disable(OWNER_ID)

    with SQLiteUnitOfWork(database)():
        restored = repositories["identities"].get_principal(OWNER_ID)

    assert restored == owner


def test_allows_disabling_owner_when_another_active_owner_exists(
    database,
    repositories,
    service,
):
    owner = make_principal(OWNER_ID)
    second_owner = make_principal(SECOND_OWNER_ID)
    workspace = make_workspace(WORKSPACE_ID, SECOND_OWNER_ID)
    memberships = (
        make_membership(
            "owner-membership",
            WORKSPACE_ID,
            OWNER_ID,
            HumanWorkspaceRole.OWNER,
        ),
        make_membership(
            "second-owner-membership",
            WORKSPACE_ID,
            SECOND_OWNER_ID,
            HumanWorkspaceRole.OWNER,
        ),
    )
    seed(
        database,
        repositories,
        (owner, second_owner),
        (workspace,),
        memberships,
    )

    disabled = service.disable(OWNER_ID)

    assert disabled.status is PrincipalStatus.DISABLED


def test_rejects_disabling_founding_owner_while_membership_is_active(
    database,
    repositories,
    service,
):
    founder = make_principal(OWNER_ID)
    second_owner = make_principal(SECOND_OWNER_ID)
    workspace = make_workspace(WORKSPACE_ID, OWNER_ID)
    memberships = (
        make_membership(
            "owner-membership",
            WORKSPACE_ID,
            OWNER_ID,
            HumanWorkspaceRole.OWNER,
        ),
        make_membership(
            "second-owner-membership",
            WORKSPACE_ID,
            SECOND_OWNER_ID,
            HumanWorkspaceRole.OWNER,
        ),
    )
    seed(
        database,
        repositories,
        (founder, second_owner),
        (workspace,),
        memberships,
    )

    with pytest.raises(
        ValueError,
        match="Founding OWNER must leave the workspace before being disabled",
    ):
        service.disable(OWNER_ID)

    with SQLiteUnitOfWork(database)():
        restored = repositories["identities"].get_principal(OWNER_ID)

    assert restored == founder


def test_checks_every_workspace_before_disabling_owner(
    database,
    repositories,
    service,
):
    owner = make_principal(OWNER_ID)
    second_owner = make_principal(SECOND_OWNER_ID)
    first_workspace = make_workspace(WORKSPACE_ID, SECOND_OWNER_ID)
    second_workspace = make_workspace(SECOND_WORKSPACE_ID, SECOND_OWNER_ID)
    memberships = (
        make_membership(
            "owner-first",
            WORKSPACE_ID,
            OWNER_ID,
            HumanWorkspaceRole.OWNER,
        ),
        make_membership(
            "second-owner-first",
            WORKSPACE_ID,
            SECOND_OWNER_ID,
            HumanWorkspaceRole.OWNER,
        ),
        make_membership(
            "owner-second",
            SECOND_WORKSPACE_ID,
            OWNER_ID,
            HumanWorkspaceRole.OWNER,
        ),
    )
    seed(
        database,
        repositories,
        (owner, second_owner),
        (first_workspace, second_workspace),
        memberships,
    )

    with pytest.raises(ValueError, match="without an active OWNER"):
        service.disable(OWNER_ID)

    with SQLiteUnitOfWork(database)():
        restored = repositories["identities"].get_principal(OWNER_ID)

    assert restored == owner


def test_revoked_owner_membership_does_not_block_disabling(
    database,
    repositories,
    service,
):
    owner = make_principal(OWNER_ID)
    workspace = make_workspace(WORKSPACE_ID, OWNER_ID)
    membership = make_membership(
        "owner-membership",
        WORKSPACE_ID,
        OWNER_ID,
        HumanWorkspaceRole.OWNER,
        HumanWorkspaceMembershipStatus.REVOKED,
    )
    seed(database, repositories, (owner,), (workspace,), (membership,))

    disabled = service.disable(OWNER_ID)

    assert disabled.status is PrincipalStatus.DISABLED


def test_archived_workspace_still_requires_an_active_owner(
    database,
    repositories,
    service,
):
    owner = make_principal(OWNER_ID)
    workspace = make_workspace(
        WORKSPACE_ID,
        OWNER_ID,
        WorkspaceStatus.ARCHIVED,
    )
    membership = make_membership(
        "owner-membership",
        WORKSPACE_ID,
        OWNER_ID,
        HumanWorkspaceRole.OWNER,
    )
    seed(database, repositories, (owner,), (workspace,), (membership,))

    with pytest.raises(
        ValueError,
        match="Founding OWNER must leave the workspace before being disabled",
    ):
        service.disable(OWNER_ID)


def test_disabling_already_disabled_principal_is_idempotent(
    database,
    repositories,
    service,
):
    principal = make_principal(MEMBER_ID).model_copy(
        update={"status": PrincipalStatus.DISABLED}
    )
    seed(database, repositories, (principal,), (), ())

    assert service.disable(MEMBER_ID) == principal


def test_disabling_missing_principal_is_rejected(service):
    with pytest.raises(ValueError, match="does not exist"):
        service.disable(PrincipalId("missing"))
