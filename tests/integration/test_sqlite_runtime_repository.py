"""Tests for SQLite runtime repository persistence."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from icm_platform.domain.primitives import RuntimeId, RuntimeRevisionId
from icm_platform.domain.runtimes import Runtime, RuntimeRevision, RuntimeStatus
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories.runtimes import (
    SQLiteRuntimeRepository,
)
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork

CREATED_AT = datetime(2026, 12, 26, tzinfo=UTC)


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "runtimes.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repository(database):
    return SQLiteRuntimeRepository(database.connection_provider)


@pytest.fixture
def runtime():
    return Runtime(
        id=RuntimeId("runtime-1"),
        created_at=CREATED_AT,
    )


@pytest.fixture
def revision():
    return RuntimeRevision(
        id=RuntimeRevisionId("runtime-revision-1"),
        runtime_id=RuntimeId("runtime-1"),
        revision_number=1,
        adapter_name="langgraph",
        adapter_version="1.0.0",
        configuration={
            "recursion_limit": 25,
            "features": ["streaming", "checkpointing"],
            "settings": {"debug": True},
        },
        created_at=CREATED_AT,
    )


def test_saves_and_retrieves_runtime(database, repository, runtime):
    with SQLiteUnitOfWork(database)():
        repository.save(runtime)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(runtime.id)

    assert restored == runtime


def test_get_returns_none_for_missing_runtime(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get(RuntimeId("missing")) is None


def test_saves_and_retrieves_revision(database, repository, runtime, revision):
    with SQLiteUnitOfWork(database)():
        repository.save(runtime)
        repository.save_revision(revision)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_revision(revision.id)

    assert restored == revision
    assert restored.configuration["features"] == ("streaming", "checkpointing")


def test_get_revision_returns_none_for_missing_revision(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get_revision(RuntimeRevisionId("missing")) is None


def test_lists_revisions_in_revision_number_order(
    database,
    repository,
    runtime,
    revision,
):
    second = revision.model_copy(
        update={
            "id": RuntimeRevisionId("runtime-revision-2"),
            "revision_number": 2,
            "adapter_version": "1.1.0",
        }
    )

    with SQLiteUnitOfWork(database)():
        repository.save(runtime)
        repository.save_revision(second)
        repository.save_revision(revision)

    with SQLiteUnitOfWork(database)():
        restored = repository.list_revisions(runtime.id)

    assert [item.revision_number for item in restored] == [1, 2]


def test_rejects_duplicate_revision_number(database, repository, runtime, revision):
    duplicate = revision.model_copy(
        update={"id": RuntimeRevisionId("runtime-revision-duplicate")}
    )

    with SQLiteUnitOfWork(database)():
        repository.save(runtime)
        repository.save_revision(revision)

        with pytest.raises(IntegrityError):
            repository.save_revision(duplicate)


def test_rejects_revision_for_missing_runtime(database, repository, revision):
    with SQLiteUnitOfWork(database)():
        with pytest.raises(IntegrityError):
            repository.save_revision(revision)


def test_rejects_duplicate_revision_id(database, repository, runtime, revision):
    changed = revision.model_copy(update={"adapter_version": "2.0.0"})

    with SQLiteUnitOfWork(database)():
        repository.save(runtime)
        repository.save_revision(revision)

        with pytest.raises(IntegrityError):
            repository.save_revision(changed)


def test_repository_requires_active_transaction(
    database, repository, runtime, revision
):
    with pytest.raises(RuntimeError, match="active transaction"):
        repository.save(runtime)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get(runtime.id)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.save_revision(revision)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get_revision(revision.id)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.list_revisions(runtime.id)


def test_save_updates_runtime_identity(database, repository, runtime):
    updated = runtime.model_copy(update={"status": RuntimeStatus.ARCHIVED})

    with SQLiteUnitOfWork(database)():
        repository.save(runtime)
        repository.save(updated)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(runtime.id)

    assert restored == updated


def test_updates_current_revision_pointer(database, repository, runtime, revision):
    updated = runtime.model_copy(update={"current_revision_id": revision.id})

    with SQLiteUnitOfWork(database)():
        repository.save(runtime)
        repository.save_revision(revision)
        repository.save(updated)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(runtime.id)

    assert restored is not None
    assert restored.current_revision_id == revision.id
