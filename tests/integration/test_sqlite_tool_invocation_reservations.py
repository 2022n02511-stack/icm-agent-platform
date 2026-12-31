"""Integration tests for SQLite tool invocation reservation persistence."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from icm_platform.application.execution_lifecycle import (
    ExecutionLifecycleApplicationService,
)
from icm_platform.domain.executions import (
    ExecutionRequest,
    WorkspaceCapture,
)
from icm_platform.domain.primitives import (
    AgentRevisionId,
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    ModelConfigSnapshotId,
    PrincipalId,
    RuntimeId,
    RuntimeRevisionId,
    TaskRevisionId,
)
from icm_platform.domain.tools import (
    ToolInvocationReservation,
    ToolInvocationStatus,
)
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories import (
    tool_approval_requests as approval_repository,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_reconciliations as reconciliation_repository,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_reservations as reservation_repository,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_snapshots as snapshot_repository,
)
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

INITIATED_BY = PrincipalId("principal-1")


@pytest.fixture
def database(tmp_path):
    """Create a SQLite database with the persistence schema."""
    db = SQLiteDatabase(tmp_path / "reservations.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repositories(database):
    """Create SQLite repositories needed by these tests."""
    provider = database.connection_provider
    return (
        SQLiteExecutionRepository(provider),
        SQLiteExecutionAttemptRepository(provider),
        SQLiteExecutionEventRepository(provider),
        reservation_repository.SQLiteToolInvocationReservationRepository(provider),
        reconciliation_repository.SQLiteToolInvocationReconciliationRepository(
            provider
        ),
        approval_repository.SQLiteToolApprovalRequestRepository(provider),
        snapshot_repository.SQLiteToolInvocationSnapshotRepository(provider),
    )


@pytest.fixture
def running_attempt(database, repositories):
    """Create a persisted running execution and attempt."""

    timestamp = datetime(2026, 12, 27, tzinfo=UTC)

    with database.engine.begin() as connection:
        connection.execute(
            principals.insert().values(
                id=INITIATED_BY,
                type="human",
                status="active",
                created_at=timestamp.isoformat(),
            )
        )

    (
        execution_repository,
        attempt_repository,
        event_repository,
        _,
        _,
        _,
        _,
    ) = repositories

    service = ExecutionLifecycleApplicationService(
        execution_repository=execution_repository,
        attempt_repository=attempt_repository,
        event_repository=event_repository,
        tool_invocation_reservation_repository=repositories[3],
        tool_invocation_reconciliation_repository=repositories[4],
        tool_invocation_snapshot_repository=repositories[6],
        tool_approval_request_repository=repositories[5],
        unit_of_work=SQLiteUnitOfWork(database),
    )

    execution_id = ExecutionId("execution-1")
    attempt_id = ExecutionAttemptId("attempt-1")

    request = ExecutionRequest(
        agent_revision_id=AgentRevisionId("agent-revision-1"),
        task_revision_id=TaskRevisionId("task-revision-1"),
        runtime_id=RuntimeId("runtime-1"),
        runtime_revision_id=RuntimeRevisionId("runtime-revision-1"),
        model_config_snapshot_id=ModelConfigSnapshotId("model-config-1"),
        workspace_capture=WorkspaceCapture(
            failure_reason="Workspace snapshot unavailable."
        ),
        input={"prompt": "Test"},
    )

    service.create_and_start(
        execution_id,
        INITIATED_BY,
        request,
        attempt_id,
        EventId("event-started"),
        timestamp,
        timestamp,
    )

    return execution_id, attempt_id


def make_reservation(**overrides: object) -> ToolInvocationReservation:
    values: dict[str, object] = {
        "id": "invocation-1",
        "execution_id": "execution-1",
        "attempt_id": "attempt-1",
        "correlation_id": "correlation-1",
        "status": ToolInvocationStatus.RESERVED,
    }
    values.update(overrides)
    return ToolInvocationReservation(**values)


def test_create_and_get_reservation(
    database,
    repositories,
    running_attempt,
) -> None:
    """Persist and retrieve a reservation."""
    repository = repositories[3]
    reservation = make_reservation()

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(reservation)

    with SQLiteUnitOfWork(database)():
        persisted = repository.get(reservation.id)

    assert persisted == reservation


def test_list_unresolved_reservations_by_attempt(
    database,
    repositories,
    running_attempt,
) -> None:
    """Only reserved invocations for the requested attempt are returned."""
    repository = repositories[3]
    reserved = make_reservation()
    succeeded = make_reservation(
        id="invocation-2",
        correlation_id="correlation-2",
    )

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(reserved)
        repository.create(succeeded)
        repository.resolve(
            succeeded.id,
            ToolInvocationStatus.SUCCEEDED,
        )

    with SQLiteUnitOfWork(database)():
        unresolved = repository.list_unresolved_by_attempt(
            reserved.execution_id,
            reserved.attempt_id,
        )

    assert unresolved == [reserved]


def test_resolve_reservation(
    database,
    repositories,
    running_attempt,
) -> None:
    """A reserved invocation can transition to succeeded."""
    repository = repositories[3]
    reservation = make_reservation()

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(reservation)
        repository.resolve(
            reservation.id,
            ToolInvocationStatus.SUCCEEDED,
        )

    with SQLiteUnitOfWork(database)():
        persisted = repository.get(reservation.id)

    assert persisted is not None
    assert persisted.status == ToolInvocationStatus.SUCCEEDED


def test_resolve_rejects_reserved_status(
    database,
    repositories,
    running_attempt,
) -> None:
    """A reservation cannot resolve to the reserved state."""
    repository = repositories[3]
    reservation = make_reservation()

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(reservation)

        with pytest.raises(ValueError, match="terminal status"):
            repository.resolve(
                reservation.id,
                ToolInvocationStatus.RESERVED,
            )


def test_resolve_rejects_already_resolved_reservation(
    database,
    repositories,
    running_attempt,
) -> None:
    """A terminal reservation cannot be resolved again."""
    repository = repositories[3]
    reservation = make_reservation()

    with SQLiteUnitOfWork(database)(write=True):
        repository.create(reservation)
        repository.resolve(
            reservation.id,
            ToolInvocationStatus.FAILED,
        )

        with pytest.raises(ValueError, match="already resolved"):
            repository.resolve(
                reservation.id,
                ToolInvocationStatus.SUCCEEDED,
            )


def test_create_rejects_terminal_reservation(
    database,
    repositories,
    running_attempt,
) -> None:
    """New reservations must start in the reserved state."""
    repository = repositories[3]
    reservation = make_reservation(
        status=ToolInvocationStatus.SUCCEEDED,
    )

    with SQLiteUnitOfWork(database)(write=True):
        with pytest.raises(ValueError, match="must be reserved"):
            repository.create(reservation)


def test_reservation_requires_existing_attempt(
    database,
    repositories,
) -> None:
    """The composite foreign key rejects an unknown execution attempt."""
    repository = repositories[3]
    reservation = make_reservation()

    with SQLiteUnitOfWork(database)(write=True):
        with pytest.raises(IntegrityError):
            repository.create(reservation)
