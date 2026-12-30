"""Tests for SQLite execution attempt repository persistence."""

from datetime import UTC, datetime

import pytest

from icm_platform.domain.executions import (
    AttemptStatus,
    Execution,
    ExecutionAttempt,
    ExecutionRequest,
    ExecutionStatus,
    WorkspaceCapture,
)
from icm_platform.domain.primitives import (
    AgentRevisionId,
    ExecutionAttemptId,
    ExecutionId,
    ModelConfigSnapshotId,
    PrincipalId,
    RuntimeId,
    RuntimeRevisionId,
    TaskRevisionId,
)
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories.attempts import (
    SQLiteExecutionAttemptRepository,
)
from icm_platform.infrastructure.persistence.repositories.executions import (
    SQLiteExecutionRepository,
)
from icm_platform.infrastructure.persistence.tables.identities import principals
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork


@pytest.fixture
def database(tmp_path):
    """Create a SQLite database with the persistence schema."""
    db = SQLiteDatabase(tmp_path / "attempts.db")
    metadata.create_all(db.engine)
    with db.engine.begin() as connection:
        connection.execute(
            principals.insert().values(
                id="principal-1",
                type="human",
                status="active",
                created_at=datetime(2026, 12, 25, tzinfo=UTC).isoformat(),
            )
        )
    yield db
    db.close()


@pytest.fixture
def repositories(database):
    """Create execution and attempt repositories."""
    return (
        SQLiteExecutionRepository(database.connection_provider),
        SQLiteExecutionAttemptRepository(database.connection_provider),
    )


@pytest.fixture
def execution():
    """Build a representative execution domain object."""
    request = ExecutionRequest(
        agent_revision_id=AgentRevisionId("agent-revision-1"),
        task_revision_id=TaskRevisionId("task-revision-1"),
        runtime_id=RuntimeId("runtime-1"),
        runtime_revision_id=RuntimeRevisionId("runtime-revision-1"),
        model_config_snapshot_id=ModelConfigSnapshotId("model-config-1"),
        workspace_capture=WorkspaceCapture(
            failure_reason="Workspace snapshot unavailable."
        ),
        input={"prompt": "Hello"},
    )

    return Execution(
        id=ExecutionId("execution-1"),
        initiated_by_principal_id=PrincipalId("principal-1"),
        request=request,
        created_at=datetime(2026, 12, 25, tzinfo=UTC),
        status=ExecutionStatus.PENDING,
    )


@pytest.fixture
def attempts():
    """Build two attempts belonging to the same execution."""
    created_at = datetime(2026, 12, 25, tzinfo=UTC)

    return [
        ExecutionAttempt(
            id=ExecutionAttemptId("attempt-2"),
            execution_id=ExecutionId("execution-1"),
            attempt_number=2,
            created_at=created_at,
        ),
        ExecutionAttempt(
            id=ExecutionAttemptId("attempt-1"),
            execution_id=ExecutionId("execution-1"),
            attempt_number=1,
            created_at=created_at,
        ),
    ]


def test_saves_and_retrieves_attempts_by_execution(
    database,
    repositories,
    execution,
    attempts,
):
    """Attempts round-trip through SQLite."""
    execution_repository, attempt_repository = repositories

    with SQLiteUnitOfWork(database)():
        execution_repository.save(execution)
        for attempt in attempts:
            attempt_repository.save(attempt)

    with SQLiteUnitOfWork(database)():
        restored = attempt_repository.list_by_execution(execution.id)

    assert restored == sorted(attempts, key=lambda item: item.attempt_number)


def test_returns_empty_list_for_execution_without_attempts(
    database,
    repositories,
    execution,
):
    """An execution without attempts returns an empty list."""
    execution_repository, attempt_repository = repositories

    with SQLiteUnitOfWork(database)():
        execution_repository.save(execution)
        result = attempt_repository.list_by_execution(execution.id)

    assert result == []


def test_save_updates_existing_attempt(
    database,
    repositories,
    execution,
    attempts,
):
    """Saving an existing attempt updates its persisted state."""
    execution_repository, attempt_repository = repositories
    original = next(item for item in attempts if item.attempt_number == 1)
    updated = original.model_copy(
        update={
            "status": AttemptStatus.RUNNING,
            "started_at": datetime(2026, 12, 25, 0, 1, tzinfo=UTC),
        }
    )

    with SQLiteUnitOfWork(database)():
        execution_repository.save(execution)
        attempt_repository.save(original)
        attempt_repository.save(updated)

    with SQLiteUnitOfWork(database)():
        restored = attempt_repository.list_by_execution(execution.id)

    assert next(item for item in restored if item.id == original.id) == updated


def test_attempts_are_ordered_by_attempt_number(
    database,
    repositories,
    execution,
    attempts,
):
    """Attempts are returned in ascending attempt-number order."""
    execution_repository, attempt_repository = repositories

    with SQLiteUnitOfWork(database)():
        execution_repository.save(execution)
        for attempt in attempts:
            attempt_repository.save(attempt)

    with SQLiteUnitOfWork(database)():
        restored = attempt_repository.list_by_execution(execution.id)

    assert [attempt.attempt_number for attempt in restored] == [1, 2]


def test_repository_rejects_operations_outside_transaction(
    database,
    repositories,
    attempts,
):
    """Attempt repository operations require an active Unit of Work."""
    _, attempt_repository = repositories

    with pytest.raises(RuntimeError, match="active transaction"):
        attempt_repository.save(attempts[0])

    with pytest.raises(RuntimeError, match="active transaction"):
        attempt_repository.list_by_execution(ExecutionId("execution-1"))
