"""Tests for SQLite execution event repository persistence."""

from datetime import UTC, datetime

import pytest

from icm_platform.domain.events import ExecutionEvent, ExecutionEventType
from icm_platform.domain.executions import (
    Execution,
    ExecutionRequest,
    ExecutionStatus,
    WorkspaceCapture,
)
from icm_platform.domain.primitives import (
    AgentRevisionId,
    CorrelationId,
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    ModelConfigSnapshotId,
    PrincipalId,
    RuntimeId,
    RuntimeRevisionId,
    TaskRevisionId,
    thaw_json,
)
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories.attempts import (
    SQLiteExecutionAttemptRepository,
)
from icm_platform.infrastructure.persistence.repositories.events import (
    SQLiteExecutionEventRepository,
)
from icm_platform.infrastructure.persistence.repositories.executions import (
    SQLiteExecutionRepository,
)
from icm_platform.infrastructure.persistence.tables.identities import principals
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork


@pytest.fixture
def database(tmp_path):
    """Create a SQLite database with the persistence schema."""
    db = SQLiteDatabase(tmp_path / "events.db")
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
    """Create execution, attempt, and event repositories."""
    provider = database.connection_provider

    return (
        SQLiteExecutionRepository(provider),
        SQLiteExecutionAttemptRepository(provider),
        SQLiteExecutionEventRepository(provider),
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
    """Build an execution attempt."""
    from icm_platform.domain.executions import ExecutionAttempt

    return [
        ExecutionAttempt(
            id=ExecutionAttemptId("attempt-1"),
            execution_id=ExecutionId("execution-1"),
            attempt_number=1,
            created_at=datetime(2026, 12, 25, tzinfo=UTC),
        )
    ]


@pytest.fixture
def events():
    """Build two events belonging to the same execution attempt."""
    timestamp = datetime(2026, 12, 25, tzinfo=UTC)

    return [
        ExecutionEvent(
            id=EventId("event-2"),
            execution_id=ExecutionId("execution-1"),
            attempt_id=ExecutionAttemptId("attempt-1"),
            correlation_id=CorrelationId("correlation-1"),
            sequence=2,
            event_type=ExecutionEventType.OUTPUT,
            timestamp=timestamp,
            payload={"text": "Hello"},
        ),
        ExecutionEvent(
            id=EventId("event-1"),
            execution_id=ExecutionId("execution-1"),
            attempt_id=ExecutionAttemptId("attempt-1"),
            correlation_id=CorrelationId("correlation-1"),
            sequence=1,
            event_type=ExecutionEventType.ATTEMPT_STARTED,
            timestamp=timestamp,
            payload={"runtime": "runtime-1", "metadata": {"source": "test"}},
        ),
    ]


def test_saves_and_retrieves_events_with_immutable_payloads(
    database,
    repositories,
    execution,
    attempts,
    events,
):
    """Events round-trip without losing payload data or immutability."""
    execution_repository, attempt_repository, event_repository = repositories

    with SQLiteUnitOfWork(database)():
        execution_repository.save(execution)
        attempt_repository.save(attempts[0])
        for event in events:
            event_repository.save(event)

    with SQLiteUnitOfWork(database)():
        restored = event_repository.list_by_execution(execution.id)

    expected = sorted(events, key=lambda event: event.sequence)
    assert len(restored) == len(expected)
    for actual, expected_event in zip(restored, expected, strict=True):
        assert actual.id == expected_event.id
        assert actual.execution_id == expected_event.execution_id
        assert actual.attempt_id == expected_event.attempt_id
        assert actual.correlation_id == expected_event.correlation_id
        assert actual.sequence == expected_event.sequence
        assert actual.event_type == expected_event.event_type
        assert actual.timestamp == expected_event.timestamp
        assert thaw_json(actual.payload) == thaw_json(expected_event.payload)

    assert restored[0].payload["runtime"] == "runtime-1"
    assert restored[0].payload["metadata"]["source"] == "test"


def test_returns_empty_list_for_execution_without_events(
    database,
    repositories,
    execution,
):
    """An execution without events returns an empty list."""
    execution_repository, _, event_repository = repositories

    with SQLiteUnitOfWork(database)():
        execution_repository.save(execution)
        result = event_repository.list_by_execution(execution.id)

    assert result == []


def test_save_rejects_modifying_existing_event(
    database,
    repositories,
    execution,
    attempts,
    events,
):
    """Saving an existing event ID with different content is rejected."""
    execution_repository, attempt_repository, event_repository = repositories
    original = next(event for event in events if event.sequence == 1)
    updated = original.model_copy(
        update={"payload": {"runtime": "runtime-2", "reason": "updated"}}
    )

    with SQLiteUnitOfWork(database)():
        execution_repository.save(execution)
        attempt_repository.save(attempts[0])
        event_repository.save(original)

    with pytest.raises(ValueError, match="append-only"):
        with SQLiteUnitOfWork(database)():
            event_repository.save(updated)

    with SQLiteUnitOfWork(database)():
        restored = event_repository.list_by_execution(execution.id)

    assert len(restored) == 1
    assert restored[0].id == original.id
    assert restored[0].sequence == original.sequence
    assert thaw_json(restored[0].payload) == thaw_json(original.payload)


def test_events_are_ordered_by_sequence(
    database,
    repositories,
    execution,
    attempts,
    events,
):
    """Events are returned in ascending sequence order."""
    execution_repository, attempt_repository, event_repository = repositories

    with SQLiteUnitOfWork(database)():
        execution_repository.save(execution)
        attempt_repository.save(attempts[0])
        for event in events:
            event_repository.save(event)

    with SQLiteUnitOfWork(database)():
        restored = event_repository.list_by_execution(execution.id)

    assert [event.sequence for event in restored] == [1, 2]


def test_repository_rejects_operations_outside_transaction(
    database,
    repositories,
    events,
):
    """Event repository operations require an active Unit of Work."""
    _, _, event_repository = repositories

    with pytest.raises(RuntimeError, match="active transaction"):
        event_repository.save(events[0])

    with pytest.raises(RuntimeError, match="active transaction"):
        event_repository.list_by_execution(ExecutionId("execution-1"))


def test_save_rejects_reusing_event_id_with_different_sequence(
    database,
    repositories,
    execution,
    attempts,
    events,
):
    """An existing event ID cannot be reused with a different sequence."""
    execution_repository, attempt_repository, event_repository = repositories
    original = next(event for event in events if event.sequence == 1)
    conflicting = original.model_copy(update={"sequence": 3})

    with SQLiteUnitOfWork(database)():
        execution_repository.save(execution)
        attempt_repository.save(attempts[0])
        event_repository.save(original)

    with pytest.raises(ValueError, match="append-only"):
        with SQLiteUnitOfWork(database)():
            event_repository.save(conflicting)
