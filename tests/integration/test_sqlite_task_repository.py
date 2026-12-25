"""Tests for SQLite task repository persistence."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from icm_platform.domain.primitives import TaskId, TaskRevisionId
from icm_platform.domain.tasks import Task, TaskRevision, TaskStatus
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories.tasks import (
    SQLiteTaskRepository,
)
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "tasks.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repository(database):
    return SQLiteTaskRepository(database.connection_provider)


@pytest.fixture
def task():
    return Task(
        id=TaskId("task-1"),
        created_at=datetime(2026, 12, 24, tzinfo=UTC),
    )


@pytest.fixture
def revision():
    return TaskRevision(
        id=TaskRevisionId("task-revision-1"),
        task_id=TaskId("task-1"),
        revision_number=1,
        name="Research Task",
        description="A research task.",
        instructions="Research the supplied topic and summarize findings.",
        input_schema={"type": "object", "properties": {"topic": {"type": "string"}}},
        expected_output_schema={"type": "object", "required": ["summary"]},
        constraints=("Use reliable sources", "Cite evidence"),
        created_at=datetime(2026, 12, 24, tzinfo=UTC),
    )


def test_saves_and_retrieves_task(database, repository, task):
    with SQLiteUnitOfWork(database)():
        repository.save(task)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(task.id)

    assert restored == task


def test_get_returns_none_for_missing_task(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get(TaskId("missing")) is None


def test_saves_and_retrieves_revision(database, repository, task, revision):
    with SQLiteUnitOfWork(database)():
        repository.save(task)
        repository.save_revision(revision)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_revision(revision.id)

    assert restored == revision
    assert restored.constraints == ("Use reliable sources", "Cite evidence")


def test_get_revision_returns_none_for_missing_revision(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get_revision(TaskRevisionId("missing")) is None


def test_lists_revisions_in_revision_number_order(database, repository, task, revision):
    second = revision.model_copy(
        update={
            "id": TaskRevisionId("task-revision-2"),
            "revision_number": 2,
            "name": "Research Task V2",
        }
    )

    with SQLiteUnitOfWork(database)():
        repository.save(task)
        repository.save_revision(second)
        repository.save_revision(revision)

    with SQLiteUnitOfWork(database)():
        restored = repository.list_revisions(task.id)

    assert [item.revision_number for item in restored] == [1, 2]


def test_rejects_duplicate_revision_number(database, repository, task, revision):
    duplicate = revision.model_copy(
        update={"id": TaskRevisionId("task-revision-duplicate")}
    )

    with SQLiteUnitOfWork(database)():
        repository.save(task)
        repository.save_revision(revision)

        with pytest.raises(IntegrityError):
            repository.save_revision(duplicate)


def test_rejects_revision_for_missing_task(database, repository, revision):
    with SQLiteUnitOfWork(database)():
        with pytest.raises(IntegrityError):
            repository.save_revision(revision)


def test_rejects_duplicate_revision_id(database, repository, task, revision):
    changed = revision.model_copy(update={"name": "Changed Task"})

    with SQLiteUnitOfWork(database)():
        repository.save(task)
        repository.save_revision(revision)

        with pytest.raises(IntegrityError):
            repository.save_revision(changed)


def test_repository_requires_active_transaction(database, repository, task, revision):
    with pytest.raises(RuntimeError, match="active transaction"):
        repository.save(task)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get(task.id)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.save_revision(revision)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get_revision(revision.id)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.list_revisions(task.id)


def test_save_updates_task_identity(database, repository, task):
    updated = task.model_copy(update={"status": TaskStatus.ARCHIVED})

    with SQLiteUnitOfWork(database)():
        repository.save(task)
        repository.save(updated)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(task.id)

    assert restored == updated


def test_updates_current_revision_pointer(database, repository, task, revision):
    updated = task.model_copy(update={"current_revision_id": revision.id})

    with SQLiteUnitOfWork(database)():
        repository.save(task)
        repository.save_revision(revision)
        repository.save(updated)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(task.id)

    assert restored is not None
    assert restored.current_revision_id == revision.id
