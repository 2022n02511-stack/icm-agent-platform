"""Tests for SQLite human workspace membership persistence."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from icm_platform.domain.identities import Principal, PrincipalStatus, PrincipalType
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

CREATED_AT = datetime(2026, 12, 24, tzinfo=UTC)


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "human-workspace-memberships.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repository(database):
    return human_workspace_memberships.SQLiteHumanWorkspaceMembershipRepository(
        database.connection_provider
    )


@pytest.fixture
def workspace_repository(database):
    return SQLiteWorkspaceRepository(database.connection_provider)


@pytest.fixture
def identity_repository(database):
    return SQLiteIdentityRepository(database.connection_provider)


@pytest.fixture
def workspace():
    return Workspace(
        id=WorkspaceId("workspace-1"),
        founding_owner_principal_id=PrincipalId("principal-1"),
        created_at=CREATED_AT,
    )


@pytest.fixture
def principal():
    return Principal(
        id=PrincipalId("principal-1"),
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )


def make_membership(**overrides: object) -> HumanWorkspaceMembership:
    values: dict[str, object] = {
        "id": HumanWorkspaceMembershipId("human-membership-1"),
        "workspace_id": WorkspaceId("workspace-1"),
        "principal_id": PrincipalId("principal-1"),
        "role": HumanWorkspaceRole.EDITOR,
        "status": HumanWorkspaceMembershipStatus.ACTIVE,
        "created_at": CREATED_AT,
        "updated_at": CREATED_AT,
    }
    values.update(overrides)
    return HumanWorkspaceMembership.model_validate(values)


def seed_dependencies(
    workspace_repository,
    identity_repository,
    workspace,
    principal,
):
    identity_repository.save_principal(principal)
    workspace_repository.save_workspace(workspace)


def test_creates_and_retrieves_membership(
    database,
    repository,
    workspace_repository,
    identity_repository,
    workspace,
    principal,
):
    membership = make_membership()

    with SQLiteUnitOfWork(database)():
        seed_dependencies(
            workspace_repository,
            identity_repository,
            workspace,
            principal,
        )
        repository.create(membership)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(membership.id)

    assert restored == membership


def test_get_returns_none_when_missing(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get(HumanWorkspaceMembershipId("missing")) is None


def test_get_for_principal_returns_membership(
    database,
    repository,
    workspace_repository,
    identity_repository,
    workspace,
    principal,
):
    membership = make_membership()

    with SQLiteUnitOfWork(database)():
        seed_dependencies(
            workspace_repository,
            identity_repository,
            workspace,
            principal,
        )
        repository.create(membership)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_for_principal(
            membership.workspace_id,
            membership.principal_id,
        )

    assert restored == membership


def test_get_for_principal_returns_none_when_missing(database, repository):
    with SQLiteUnitOfWork(database)():
        assert (
            repository.get_for_principal(
                WorkspaceId("workspace-1"),
                PrincipalId("principal-1"),
            )
            is None
        )


def test_lists_memberships_in_creation_order(
    database,
    repository,
    workspace_repository,
    identity_repository,
    workspace,
):
    first_principal = Principal(
        id=PrincipalId("principal-1"),
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    second_principal = Principal(
        id=PrincipalId("principal-2"),
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    first = make_membership()
    second = make_membership(
        id=HumanWorkspaceMembershipId("human-membership-2"),
        principal_id=second_principal.id,
    )

    with SQLiteUnitOfWork(database)():
        identity_repository.save_principal(first_principal)
        identity_repository.save_principal(second_principal)
        workspace_repository.save_workspace(workspace)
        repository.create(first)
        repository.create(second)

    with SQLiteUnitOfWork(database)():
        restored = repository.list_for_workspace(workspace.id)

    assert restored == (first, second)


def test_updates_membership_role_and_status(
    database,
    repository,
    workspace_repository,
    identity_repository,
    workspace,
    principal,
):
    membership = make_membership()
    updated = membership.model_copy(
        update={
            "role": HumanWorkspaceRole.ADMIN,
            "status": HumanWorkspaceMembershipStatus.REVOKED,
            "updated_at": datetime(2026, 12, 25, tzinfo=UTC),
        }
    )

    with SQLiteUnitOfWork(database)():
        seed_dependencies(
            workspace_repository,
            identity_repository,
            workspace,
            principal,
        )
        repository.create(membership)
        repository.update(updated)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(membership.id)

    assert restored == updated


def test_update_rejects_missing_membership(database, repository):
    with SQLiteUnitOfWork(database)():
        with pytest.raises(ValueError, match="does not exist"):
            repository.update(make_membership())


def test_update_cannot_change_membership_identity(
    database,
    repository,
    workspace_repository,
    identity_repository,
    workspace,
    principal,
):
    membership = make_membership()
    changed = membership.model_copy(update={"principal_id": PrincipalId("principal-2")})

    with SQLiteUnitOfWork(database)():
        seed_dependencies(
            workspace_repository,
            identity_repository,
            workspace,
            principal,
        )
        repository.create(membership)

        with pytest.raises(ValueError, match="cannot change its identity"):
            repository.update(changed)


def test_rejects_duplicate_workspace_principal_membership(
    database,
    repository,
    workspace_repository,
    identity_repository,
    workspace,
    principal,
):
    membership = make_membership()
    duplicate = make_membership(id=HumanWorkspaceMembershipId("human-membership-2"))

    with SQLiteUnitOfWork(database)():
        seed_dependencies(
            workspace_repository,
            identity_repository,
            workspace,
            principal,
        )
        repository.create(membership)

        with pytest.raises(IntegrityError):
            repository.create(duplicate)


def test_rejects_membership_for_missing_workspace(
    database,
    repository,
    identity_repository,
    principal,
):
    with SQLiteUnitOfWork(database)():
        identity_repository.save_principal(principal)

        with pytest.raises(IntegrityError):
            repository.create(make_membership())


def test_rejects_membership_for_missing_principal(
    database,
    repository,
    workspace_repository,
    identity_repository,
    workspace,
):
    founder = Principal(
        id=PrincipalId("founder-1"),
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )
    workspace_with_founder = workspace.model_copy(
        update={"founding_owner_principal_id": founder.id}
    )

    with SQLiteUnitOfWork(database)():
        identity_repository.save_principal(founder)
        workspace_repository.save_workspace(workspace_with_founder)

        with pytest.raises(IntegrityError):
            repository.create(make_membership())


def test_repository_requires_active_transaction(database, repository):
    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get(HumanWorkspaceMembershipId("missing"))

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get_for_principal(
            WorkspaceId("workspace-1"),
            PrincipalId("principal-1"),
        )

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.list_for_workspace(WorkspaceId("workspace-1"))

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.create(make_membership())

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.update(make_membership())
