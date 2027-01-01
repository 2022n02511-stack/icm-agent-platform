"""Tests for SQLite checkpoint repository persistence."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError

from icm_platform.domain.checkpoints import Checkpoint
from icm_platform.domain.primitives import (
    CheckpointId,
    ExecutionAttemptId,
    ExecutionId,
    RuntimeId,
)
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories.checkpoints import (
    SQLiteCheckpointRepository,
)
from icm_platform.infrastructure.persistence.tables import (
    execution_attempts,
    executions,
    runtime_revisions,
    runtimes,
)
from icm_platform.infrastructure.persistence.tables.identities import principals
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork

CREATED_AT = datetime(2026, 12, 25, tzinfo=UTC)


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "checkpoints.db")
    metadata.create_all(db.engine)

    with db.engine.begin() as connection:
        connection.execute(
            insert(principals).values(
                id="principal-1",
                type="human",
                status="active",
                created_at=CREATED_AT.isoformat(),
            )
        )
        connection.execute(
            insert(executions).values(
                id="execution-1",
                initiated_by_principal_id="principal-1",
                request="{}",
                created_at=CREATED_AT.isoformat(),
                status="succeeded",
                current_attempt_id=None,
            )
        )
        connection.execute(
            insert(execution_attempts).values(
                id="attempt-1",
                execution_id="execution-1",
                attempt_number=1,
                status="succeeded",
                created_at=CREATED_AT.isoformat(),
                started_at=CREATED_AT.isoformat(),
                finished_at=CREATED_AT.isoformat(),
                recovered_from_attempt_id=None,
            )
        )
        connection.execute(
            executions.update()
            .where(executions.c.id == "execution-1")
            .values(current_attempt_id="attempt-1")
        )
        connection.execute(
            insert(runtimes).values(
                id="runtime-1",
                created_at=CREATED_AT.isoformat(),
                current_revision_id="runtime-revision-1",
                status="active",
            )
        )
        connection.execute(
            insert(runtime_revisions).values(
                id="runtime-revision-1",
                runtime_id="runtime-1",
                revision_number=1,
                adapter_name="test",
                adapter_version="1.0",
                configuration="{}",
                created_at=CREATED_AT.isoformat(),
            )
        )

    yield db
    db.close()


@pytest.fixture
def repository(database):
    return SQLiteCheckpointRepository(database.connection_provider)


def make_checkpoint(**overrides: object) -> Checkpoint:
    values: dict[str, object] = {
        "id": CheckpointId("checkpoint-1"),
        "execution_id": ExecutionId("execution-1"),
        "attempt_id": ExecutionAttemptId("attempt-1"),
        "runtime_id": RuntimeId("runtime-1"),
        "created_at": CREATED_AT,
        "storage_ref": "checkpoints/checkpoint-1",
        "content_digest": "a" * 64,
        "metadata": {"provider": "test", "version": 1},
    }
    values.update(overrides)
    return Checkpoint.model_validate(values)


def test_saves_and_retrieves_checkpoint(database, repository):
    checkpoint = make_checkpoint()

    with SQLiteUnitOfWork(database)():
        repository.save(checkpoint)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(checkpoint.id)

    assert restored == checkpoint


def test_get_returns_none_for_missing_checkpoint(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get(CheckpointId("missing")) is None


def test_lists_checkpoints_by_attempt_in_deterministic_order(
    database,
    repository,
):
    second = make_checkpoint(
        id=CheckpointId("checkpoint-2"),
        storage_ref="checkpoints/checkpoint-2",
    )
    first = make_checkpoint()

    with SQLiteUnitOfWork(database)():
        repository.save(second)
        repository.save(first)

    with SQLiteUnitOfWork(database)():
        restored = repository.list_by_attempt(
            ExecutionAttemptId("attempt-1")
        )

    assert [checkpoint.id for checkpoint in restored] == [
        CheckpointId("checkpoint-1"),
        CheckpointId("checkpoint-2"),
    ]


def test_returns_empty_list_for_attempt_without_checkpoints(
    database,
    repository,
):
    with SQLiteUnitOfWork(database)():
        assert repository.list_by_attempt(
            ExecutionAttemptId("attempt-1")
        ) == []


def test_rejects_duplicate_checkpoint_id(database, repository):
    checkpoint = make_checkpoint()

    with SQLiteUnitOfWork(database)():
        repository.save(checkpoint)

        with pytest.raises(IntegrityError):
            repository.save(checkpoint)


def test_rejects_checkpoint_for_missing_attempt(database, repository):
    checkpoint = make_checkpoint(
        attempt_id=ExecutionAttemptId("missing"),
    )

    with SQLiteUnitOfWork(database)():
        with pytest.raises(IntegrityError):
            repository.save(checkpoint)


def test_rejects_checkpoint_for_missing_runtime(database, repository):
    checkpoint = make_checkpoint(runtime_id=RuntimeId("missing"))

    with SQLiteUnitOfWork(database)():
        with pytest.raises(IntegrityError):
            repository.save(checkpoint)


def test_repository_requires_active_transaction(database, repository):
    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get(CheckpointId("checkpoint-1"))

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.save(make_checkpoint())

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.list_by_attempt(ExecutionAttemptId("attempt-1"))


def test_checkpoint_metadata_round_trips_as_immutable_json(
    database,
    repository,
):
    checkpoint = make_checkpoint(
        metadata={
            "details": {"enabled": True},
            "tags": ["recovery", "runtime"],
        }
    )

    with SQLiteUnitOfWork(database)():
        repository.save(checkpoint)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(checkpoint.id)

    assert restored == checkpoint
    assert restored is not None
    assert restored.metadata == checkpoint.metadata