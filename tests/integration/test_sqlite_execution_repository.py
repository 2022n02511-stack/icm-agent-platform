"""Tests for SQLite execution repository persistence."""

from datetime import UTC, datetime

import pytest

from icm_platform.domain.executions import (
    Execution,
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
from icm_platform.infrastructure.persistence.repositories.executions import (
    SQLiteExecutionRepository,
)
from icm_platform.infrastructure.persistence.tables.executions import (
    execution_attempts,
)
from icm_platform.infrastructure.persistence.tables.identities import principals
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork


@pytest.fixture
def database(tmp_path):
    """Create a SQLite database with the persistence schema."""
    db = SQLiteDatabase(tmp_path / "executions.db")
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
def repository(database):
    """Create an execution repository."""
    return SQLiteExecutionRepository(database.connection_provider)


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
        input={"prompt": "Hello", "settings": {"temperature": 0.2}},
        stage_path="stages/02-script",
    )

    return Execution(
        id=ExecutionId("execution-1"),
        initiated_by_principal_id=PrincipalId("principal-1"),
        request=request,
        created_at=datetime(2026, 12, 25, tzinfo=UTC),
        status=ExecutionStatus.PENDING,
    )


def test_saves_and_retrieves_execution(database, repository, execution):
    """An execution round-trips through SQLite without losing domain data."""
    with SQLiteUnitOfWork(database)():
        repository.save(execution)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(execution.id)

    assert restored == execution


def test_get_returns_none_for_missing_execution(database, repository):
    """Missing executions return None."""
    with SQLiteUnitOfWork(database)():
        result = repository.get(ExecutionId("missing"))

    assert result is None


def test_save_updates_existing_execution(database, repository, execution):
    """Saving an existing execution updates its persisted state."""
    updated = execution.model_copy(
        update={
            "status": ExecutionStatus.RUNNING,
            "current_attempt_id": ExecutionAttemptId("attempt-1"),
        }
    )

    with SQLiteUnitOfWork(database)():
        repository.save(execution)

    with database.engine.begin() as connection:
        connection.execute(
            execution_attempts.insert().values(
                id="attempt-1",
                execution_id=execution.id,
                attempt_number=1,
                status="pending",
                created_at=execution.created_at.isoformat(),
            )
        )

    with SQLiteUnitOfWork(database)():
        repository.save(updated)

    with SQLiteUnitOfWork(database)():
        restored = repository.get(execution.id)

    assert restored == updated


def test_repository_rejects_operations_outside_transaction(
    database,
    repository,
    execution,
):
    """Repository operations require an active Unit of Work."""
    with pytest.raises(RuntimeError, match="active transaction"):
        repository.save(execution)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get(execution.id)
