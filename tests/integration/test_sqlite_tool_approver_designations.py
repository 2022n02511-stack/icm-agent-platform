"""Integration tests for SQLite workspace-scoped tool approver designations."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from icm_platform.domain.primitives import PrincipalId, WorkspaceId
from icm_platform.domain.tools import ToolApproverDesignation
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories import (
    tool_approver_designations as designation_repository,
)
from icm_platform.infrastructure.persistence.tables.identities import principals
from icm_platform.infrastructure.persistence.tables.workspaces import workspaces
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork

DESIGNATED_AT = datetime(2026, 12, 30, 12, tzinfo=UTC)
WORKSPACE_ID = WorkspaceId("workspace-1")
PRINCIPAL_ID = PrincipalId("principal-1")
DESIGNATOR_ID = PrincipalId("principal-2")
REVOKER_ID = PrincipalId("principal-3")


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "tool-approvers.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repository(database):
    return designation_repository.SQLiteToolApproverDesignationRepository(
        database.connection_provider
    )


@pytest.fixture
def persisted_parents(database):
    """Persist the workspace and principals referenced by designations."""
    with database.engine.begin() as connection:
        connection.execute(
            principals.insert(),
            [
                {
                    "id": str(principal_id),
                    "type": "human",
                    "status": "active",
                    "created_at": DESIGNATED_AT.isoformat(),
                }
                for principal_id in (
                    PRINCIPAL_ID,
                    DESIGNATOR_ID,
                    REVOKER_ID,
                )
            ],
        )
        connection.execute(
            workspaces.insert().values(
                id=str(WORKSPACE_ID),
                founding_owner_principal_id=str(PRINCIPAL_ID),
                created_at=DESIGNATED_AT.isoformat(),
                status="active",
            )
        )


def make_designation(**overrides: object) -> ToolApproverDesignation:
    values: dict[str, object] = {
        "id": "designation-1",
        "workspace_id": WORKSPACE_ID,
        "principal_id": PRINCIPAL_ID,
        "designated_by_principal_id": DESIGNATOR_ID,
        "designated_at": DESIGNATED_AT,
    }
    values.update(overrides)
    return ToolApproverDesignation(**values)


def test_creates_and_retrieves_designation(
    database,
    repository,
    persisted_parents,
):
    designation = make_designation()

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(designation)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(designation.id)

    assert restored == designation


def test_get_returns_none_when_missing(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get("missing") is None


def test_lists_designations_for_workspace(
    database,
    repository,
    persisted_parents,
):
    first = make_designation(id="designation-1")
    second = make_designation(
        id="designation-2",
        principal_id=REVOKER_ID,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(second)
        repository.create(first)

    with SQLiteUnitOfWork(database)():
        restored = repository.list_for_workspace(WORKSPACE_ID)

    assert restored == (first, second)


def test_get_active_returns_active_designation(
    database,
    repository,
    persisted_parents,
):
    designation = make_designation()

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(designation)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_active(WORKSPACE_ID, PRINCIPAL_ID)

    assert restored == designation


def test_get_active_returns_none_after_revocation(
    database,
    repository,
    persisted_parents,
):
    designation = make_designation()
    revoked = designation.revoke(
        REVOKER_ID,
        DESIGNATED_AT.replace(hour=13),
    )

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(designation)
        repository.revoke(revoked)

    with SQLiteUnitOfWork(database)():
        assert repository.get_active(WORKSPACE_ID, PRINCIPAL_ID) is None
        assert repository.get(designation.id) == revoked


def test_revoke_rejects_already_revoked_designation(
    database,
    repository,
    persisted_parents,
):
    designation = make_designation()
    revoked = designation.revoke(
        REVOKER_ID,
        DESIGNATED_AT.replace(hour=13),
    )

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(designation)
        repository.revoke(revoked)

    with SQLiteUnitOfWork(database)(write=True):
        with pytest.raises(ValueError, match="does not exist or is already revoked"):
            repository.revoke(revoked)


def test_create_rejects_missing_workspace(database, repository, persisted_parents):
    designation = make_designation(workspace_id=WorkspaceId("missing"))

    with pytest.raises(IntegrityError):
        with SQLiteUnitOfWork(database)(write=True):
            repository.create(designation)


def test_create_rejects_missing_principal(database, repository, persisted_parents):
    designation = make_designation(principal_id=PrincipalId("missing"))

    with pytest.raises(IntegrityError):
        with SQLiteUnitOfWork(database)(write=True):
            repository.create(designation)


def test_rejects_duplicate_active_designation(
    database,
    repository,
    persisted_parents,
):
    designation = make_designation()
    duplicate = make_designation(id="designation-duplicate")

    with pytest.raises(IntegrityError):
        with SQLiteUnitOfWork(database)(write=True):
            repository.create(designation)
            repository.create(duplicate)


def test_allows_redesignation_after_revocation(
    database,
    repository,
    persisted_parents,
):
    designation = make_designation()
    revoked_at = DESIGNATED_AT + timedelta(minutes=30)
    revoked = designation.revoke(REVOKER_ID, revoked_at)

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(designation)
        repository.revoke(revoked)

    replacement = make_designation(
        id="designation-replacement",
        designated_at=revoked_at + timedelta(minutes=1),
    )

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(replacement)

    with SQLiteUnitOfWork(database)():
        assert repository.get_active(WORKSPACE_ID, PRINCIPAL_ID) == replacement


def test_revoke_rejects_modified_designation_metadata(
    database,
    repository,
    persisted_parents,
):
    designation = make_designation()

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(designation)

    modified = designation.model_copy(update={"principal_id": REVOKER_ID}).revoke(
        REVOKER_ID,
        DESIGNATED_AT + timedelta(minutes=30),
    )

    with SQLiteUnitOfWork(database)(write=True):
        with pytest.raises(
            ValueError,
            match="does not match the persisted designation",
        ):
            repository.revoke(modified)

    with SQLiteUnitOfWork(database)():
        assert repository.get(designation.id) == designation
