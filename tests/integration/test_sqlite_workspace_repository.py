"""Tests for SQLite workspace repository persistence."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from icm_platform.domain.identities import (
    Principal,
    PrincipalStatus,
    PrincipalType,
)
from icm_platform.domain.primitives import PrincipalId, WorkspaceId, WorkspaceSnapshotId
from icm_platform.domain.workspaces import (
    Workspace,
    WorkspaceSnapshot,
    WorkspaceSnapshotFile,
    WorkspaceStatus,
)
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories.identities import (
    SQLiteIdentityRepository,
)
from icm_platform.infrastructure.persistence.repositories.workspaces import (
    SQLiteWorkspaceRepository,
)
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork

CREATED_AT = datetime(2026, 12, 24, tzinfo=UTC)


@pytest.fixture
def identity_repository(database):
    return SQLiteIdentityRepository(database.connection_provider)


@pytest.fixture
def principal():
    return Principal(
        id=PrincipalId("principal-1"),
        type=PrincipalType.HUMAN,
        status=PrincipalStatus.ACTIVE,
        created_at=CREATED_AT,
    )


@pytest.fixture(autouse=True)
def seed_founding_owner(database, identity_repository, principal):
    with SQLiteUnitOfWork(database)():
        identity_repository.save_principal(principal)


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "workspaces.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repository(database):
    return SQLiteWorkspaceRepository(database.connection_provider)


@pytest.fixture
def workspace():
    return Workspace(
        id=WorkspaceId("workspace-1"),
        founding_owner_principal_id=PrincipalId("principal-1"),
        created_at=CREATED_AT,
    )


def make_file(
    path: str = "references/conventions.md",
    digest: str = "a" * 64,
) -> WorkspaceSnapshotFile:
    return WorkspaceSnapshotFile(
        path=path,
        content_digest=digest,
        size_bytes=128,
        storage_ref=f"sha256:{digest}",
    )


def make_snapshot(**overrides: object) -> WorkspaceSnapshot:
    values: dict[str, object] = {
        "id": WorkspaceSnapshotId("snapshot-1"),
        "workspace_id": WorkspaceId("workspace-1"),
        "version": 1,
        "content_digest": "c" * 64,
        "created_at": CREATED_AT,
        "created_by": None,
        "files": (
            make_file(),
            make_file("stages/discovery/CONTEXT.md", "b" * 64),
        ),
    }
    values.update(overrides)
    return WorkspaceSnapshot.model_validate(values)


def test_saves_and_retrieves_workspace(database, repository, workspace):
    with SQLiteUnitOfWork(database)():
        repository.save_workspace(workspace)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_workspace(workspace.id)

    assert restored == workspace


def test_get_workspace_returns_none_when_missing(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get_workspace(WorkspaceId("missing")) is None


def test_saves_and_retrieves_snapshot_with_manifest(
    database,
    repository,
    workspace,
):
    snapshot = make_snapshot()

    with SQLiteUnitOfWork(database)():
        repository.save_workspace(workspace)
        repository.save_snapshot(snapshot)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_snapshot(snapshot.id)

    assert restored == snapshot
    assert restored is not None
    assert len(restored.files) == 2


def test_get_snapshot_returns_none_when_missing(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get_snapshot(WorkspaceSnapshotId("missing")) is None


def test_saves_and_retrieves_snapshot_with_empty_manifest(
    database,
    repository,
    workspace,
):
    snapshot = make_snapshot(files=())

    with SQLiteUnitOfWork(database)():
        repository.save_workspace(workspace)
        repository.save_snapshot(snapshot)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_snapshot(snapshot.id)

    assert restored == snapshot
    assert restored is not None
    assert restored.files == ()


def test_lists_snapshots_in_version_order(database, repository, workspace):
    first = make_snapshot()
    second = make_snapshot(
        id=WorkspaceSnapshotId("snapshot-2"),
        version=2,
    )

    with SQLiteUnitOfWork(database)():
        repository.save_workspace(workspace)
        repository.save_snapshot(second)
        repository.save_snapshot(first)

    with SQLiteUnitOfWork(database)():
        restored = repository.list_snapshots(workspace.id)

    assert [snapshot.version for snapshot in restored] == [1, 2]


def test_rejects_duplicate_snapshot_version(database, repository, workspace):
    first = make_snapshot()
    duplicate = make_snapshot(id=WorkspaceSnapshotId("snapshot-duplicate"))

    with SQLiteUnitOfWork(database)():
        repository.save_workspace(workspace)
        repository.save_snapshot(first)

        with pytest.raises(IntegrityError):
            repository.save_snapshot(duplicate)


def test_rejects_duplicate_snapshot_id(database, repository, workspace):
    first = make_snapshot()
    changed = make_snapshot(
        version=2,
        content_digest="d" * 64,
    )

    with SQLiteUnitOfWork(database)():
        repository.save_workspace(workspace)
        repository.save_snapshot(first)

        with pytest.raises(IntegrityError):
            repository.save_snapshot(changed)


def test_rejects_snapshot_for_missing_workspace(database, repository):
    with SQLiteUnitOfWork(database)():
        with pytest.raises(IntegrityError):
            repository.save_snapshot(make_snapshot())


def test_rejects_duplicate_manifest_path_at_database_level(
    database,
    repository,
    workspace,
):
    snapshot = make_snapshot()

    with SQLiteUnitOfWork(database)():
        repository.save_workspace(workspace)
        repository.save_snapshot(snapshot)

        # The domain model already rejects duplicate paths.
        # This test will exercise the database constraint directly
        # once the repository schema is implemented.
        from icm_platform.infrastructure.persistence.tables import (
            workspace_snapshot_files,
        )

        with pytest.raises(IntegrityError):
            database.connection_provider.connection.execute(
                workspace_snapshot_files.insert().values(
                    snapshot_id=str(snapshot.id),
                    path=snapshot.files[0].path,
                    content_digest="e" * 64,
                    size_bytes=1,
                    storage_ref="sha256:" + "e" * 64,
                )
            )


def test_repository_requires_active_transaction(database, repository):
    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get_workspace(WorkspaceId("workspace-1"))

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.save_workspace(
            Workspace(
                id=WorkspaceId("workspace-1"),
                founding_owner_principal_id=PrincipalId("principal-1"),
                created_at=CREATED_AT,
            )
        )

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get_snapshot(WorkspaceSnapshotId("snapshot-1"))

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.save_snapshot(make_snapshot())


def test_save_updates_workspace_identity(database, repository, workspace):
    updated = workspace.model_copy(update={"status": WorkspaceStatus.ARCHIVED})

    with SQLiteUnitOfWork(database)():
        repository.save_workspace(workspace)
        repository.save_workspace(updated)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_workspace(workspace.id)

    assert restored == updated


def test_snapshot_and_manifest_are_rolled_back_together(
    database,
    repository,
    workspace,
):
    snapshot = make_snapshot()

    with pytest.raises(RuntimeError, match="rollback"):
        with SQLiteUnitOfWork(database)():
            repository.save_workspace(workspace)
            repository.save_snapshot(snapshot)
            raise RuntimeError("rollback")

    with SQLiteUnitOfWork(database)():
        assert repository.get_workspace(workspace.id) is None
        assert repository.get_snapshot(snapshot.id) is None
