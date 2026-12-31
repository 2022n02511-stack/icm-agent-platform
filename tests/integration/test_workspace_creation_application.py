"""Integration tests for atomic workspace creation."""

from datetime import UTC, datetime

import pytest

from icm_platform.application.workspace_creation import (
    WorkspaceCreationApplicationService,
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
    HumanWorkspaceRole,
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
PRINCIPAL_ID = PrincipalId("principal-1")
WORKSPACE_ID = WorkspaceId("workspace-1")
MEMBERSHIP_ID = HumanWorkspaceMembershipId("membership-1")


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "workspace-creation.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def workspace_repository(database):
    return SQLiteWorkspaceRepository(database.connection_provider)


@pytest.fixture
def membership_repository(database):
    return human_workspace_memberships.SQLiteHumanWorkspaceMembershipRepository(
        database.connection_provider
    )


@pytest.fixture
def identity_repository(database):
    return SQLiteIdentityRepository(database.connection_provider)


@pytest.fixture
def principal():
    return Principal(
        id=PRINCIPAL_ID,
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )


@pytest.fixture
def service(
    database,
    workspace_repository,
    membership_repository,
    identity_repository,
):
    return WorkspaceCreationApplicationService(
        workspace_repository=workspace_repository,
        membership_repository=membership_repository,
        identity_repository=identity_repository,
        unit_of_work=SQLiteUnitOfWork(database),
        workspace_id_factory=lambda: WORKSPACE_ID,
        membership_id_factory=lambda: MEMBERSHIP_ID,
        clock=lambda: CREATED_AT,
    )


def test_creates_workspace_and_assigns_creator_as_owner(
    database,
    service,
    workspace_repository,
    membership_repository,
    identity_repository,
    principal,
):
    with SQLiteUnitOfWork(database)(write=True):
        identity_repository.save_principal(principal)

    workspace = service.create(PRINCIPAL_ID)

    with SQLiteUnitOfWork(database)():
        restored_workspace = workspace_repository.get_workspace(WORKSPACE_ID)
        membership = membership_repository.get(MEMBERSHIP_ID)

    assert restored_workspace == workspace
    assert workspace.status is WorkspaceStatus.ACTIVE
    assert workspace.created_at == CREATED_AT

    assert membership is not None
    assert membership.workspace_id == WORKSPACE_ID
    assert membership.principal_id == PRINCIPAL_ID
    assert membership.role is HumanWorkspaceRole.OWNER


def test_rejects_missing_creator(
    service,
    workspace_repository,
    database,
):
    with pytest.raises(ValueError, match="creator does not exist"):
        service.create(PRINCIPAL_ID)

    with SQLiteUnitOfWork(database)():
        assert workspace_repository.get_workspace(WORKSPACE_ID) is None


@pytest.mark.parametrize(
    ("principal_type", "principal_status", "message"),
    [
        (
            PrincipalType.SERVICE,
            PrincipalStatus.ACTIVE,
            "Only human principals",
        ),
        (
            PrincipalType.HUMAN,
            PrincipalStatus.DISABLED,
            "Disabled principals",
        ),
    ],
)
def test_rejects_ineligible_creator(
    database,
    service,
    identity_repository,
    workspace_repository,
    principal_type,
    principal_status,
    message,
):
    ineligible = Principal(
        id=PRINCIPAL_ID,
        type=principal_type,
        status=principal_status,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        identity_repository.save_principal(ineligible)

    with pytest.raises(ValueError, match=message):
        service.create(PRINCIPAL_ID)

    with SQLiteUnitOfWork(database)():
        assert workspace_repository.get_workspace(WORKSPACE_ID) is None


def test_rejects_duplicate_workspace_id(
    database,
    service,
    identity_repository,
    workspace_repository,
    principal,
):
    with SQLiteUnitOfWork(database)(write=True):
        identity_repository.save_principal(principal)

    service.create(PRINCIPAL_ID)

    with pytest.raises(ValueError, match="Workspace already exists"):
        service.create(PRINCIPAL_ID)

    with SQLiteUnitOfWork(database)():
        assert workspace_repository.get_workspace(WORKSPACE_ID) is not None


def test_rolls_back_workspace_when_initial_membership_creation_fails(
    database,
    workspace_repository,
    identity_repository,
    principal,
):
    class FailingMembershipRepository:
        def create(self, membership: HumanWorkspaceMembership) -> None:
            raise RuntimeError("Simulated membership persistence failure.")

    service = WorkspaceCreationApplicationService(
        workspace_repository=workspace_repository,
        membership_repository=FailingMembershipRepository(),
        identity_repository=identity_repository,
        unit_of_work=SQLiteUnitOfWork(database),
        workspace_id_factory=lambda: WORKSPACE_ID,
        membership_id_factory=lambda: MEMBERSHIP_ID,
        clock=lambda: CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        identity_repository.save_principal(principal)

    with pytest.raises(RuntimeError, match="Simulated membership"):
        service.create(PRINCIPAL_ID)

    with SQLiteUnitOfWork(database)():
        assert workspace_repository.get_workspace(WORKSPACE_ID) is None
