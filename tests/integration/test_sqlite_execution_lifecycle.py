"""Integration tests for SQLite-backed execution lifecycle operations."""

from datetime import UTC, datetime, timedelta

import pytest

from icm_platform.application.execution_lifecycle import (
    ExecutionLifecycleApplicationService,
)
from icm_platform.application.tool_authorization import ToolAuthorizationResult
from icm_platform.application.tool_invocation import (
    ExecutionScopedToolInvoker,
)
from icm_platform.domain.agents import AgentRevision
from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.executions import (
    AttemptStatus,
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
    FrozenObject,
    ModelConfigSnapshotId,
    PrincipalId,
    RuntimeId,
    RuntimeRevisionId,
    TaskRevisionId,
    ToolInvocationId,
    thaw_json,
)
from icm_platform.domain.runtimes import RuntimeEvent
from icm_platform.domain.tools import (
    ToolInvocation,
    ToolInvocationReservation,
    ToolInvocationStatus,
)
from icm_platform.domain.tools.policy import (
    AuthorizationDecision,
    AuthorizationOutcome,
)
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories import (
    tool_approval_requests as approvals,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_reconciliations as reconciliations,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_reservations as reservations,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_snapshots as snapshots,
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
    db = SQLiteDatabase(tmp_path / "lifecycle.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture(autouse=True)
def seed_principal(database):
    with database.engine.begin() as connection:
        connection.execute(
            principals.insert().values(
                id=INITIATED_BY,
                type="human",
                status="active",
                created_at=datetime(2026, 12, 25, tzinfo=UTC).isoformat(),
            )
        )


@pytest.fixture
def repositories(database):
    """Create all SQLite execution repositories."""
    provider = database.connection_provider

    return (
        SQLiteExecutionRepository(provider),
        SQLiteExecutionAttemptRepository(provider),
        SQLiteExecutionEventRepository(provider),
        reservations.SQLiteToolInvocationReservationRepository(provider),
        reconciliations.SQLiteToolInvocationReconciliationRepository(provider),
        approvals.SQLiteToolApprovalRequestRepository(provider),
        snapshots.SQLiteToolInvocationSnapshotRepository(provider),
    )


@pytest.fixture
def service(database, repositories):
    """Create the execution lifecycle application service."""
    return ExecutionLifecycleApplicationService(
        execution_repository=repositories[0],
        attempt_repository=repositories[1],
        event_repository=repositories[2],
        tool_invocation_reservation_repository=repositories[3],
        tool_invocation_reconciliation_repository=repositories[4],
        tool_approval_request_repository=repositories[5],
        tool_invocation_snapshot_repository=repositories[6],
        unit_of_work=SQLiteUnitOfWork(database),
    )


@pytest.fixture
def execution_request():
    """Build a representative execution request."""
    return ExecutionRequest(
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


def start_running_execution(
    service,
    execution_request,
    execution_id,
    initiated_by_principal_id=INITIATED_BY,
):
    """Create and start an execution for lifecycle concurrency tests."""
    attempt_id = ExecutionAttemptId(f"{execution_id}-attempt")
    service.create_and_start(
        execution_id,
        initiated_by_principal_id,
        execution_request,
        attempt_id,
        EventId(f"{execution_id}-started"),
        datetime(2026, 12, 27, tzinfo=UTC),
        datetime(2026, 12, 27, 0, 1, tzinfo=UTC),
    )
    return attempt_id


def reserve_unresolved_tool_invocation(
    database,
    repositories,
    execution_id: ExecutionId,
    attempt_id: ExecutionAttemptId,
    invocation_id: str = "invocation-unresolved",
) -> None:
    """Persist an unresolved tool invocation for a running attempt."""
    reservation = ToolInvocationReservation(
        id=ToolInvocationId(invocation_id),
        execution_id=execution_id,
        attempt_id=attempt_id,
        correlation_id=CorrelationId(f"correlation-{invocation_id}"),
        status=ToolInvocationStatus.RESERVED,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories[3].create(reservation)


def test_execution_lifecycle_persists_across_transactions(
    database,
    repositories,
    service,
    execution_request,
):
    """Create, attach, start, and finish persist a complete execution."""
    execution_id = ExecutionId("execution-1")
    attempt_id = ExecutionAttemptId("attempt-1")
    base_time = datetime(2026, 12, 25, tzinfo=UTC)

    created = service.create(
        execution_id,
        INITIATED_BY,
        execution_request,
        base_time,
    )

    assert created.status == ExecutionStatus.PENDING

    attached_execution, attempt = service.attach_initial_attempt(
        execution_id,
        attempt_id,
        base_time + timedelta(seconds=1),
    )

    assert attached_execution.current_attempt_id == attempt_id
    assert attempt.status == AttemptStatus.PENDING

    started_execution, started_attempt = service.start(
        execution_id,
        EventId("event-started"),
        base_time + timedelta(seconds=2),
    )

    assert started_execution.status == ExecutionStatus.RUNNING
    assert started_attempt.status == AttemptStatus.RUNNING

    finished_execution, finished_attempt = service.finish(
        execution_id,
        AttemptStatus.SUCCEEDED,
        EventId("event-succeeded"),
        base_time + timedelta(seconds=3),
    )

    assert finished_execution.status == ExecutionStatus.SUCCEEDED
    assert finished_attempt.status == AttemptStatus.SUCCEEDED

    execution_repository, attempt_repository, event_repository, *_ = repositories

    with SQLiteUnitOfWork(database)():
        restored_execution = execution_repository.get(execution_id)
        restored_attempts = attempt_repository.list_by_execution(execution_id)
        restored_events = event_repository.list_by_execution(execution_id)

    assert restored_execution == finished_execution
    assert restored_attempts == [finished_attempt]
    assert [event.sequence for event in restored_events] == [1, 2]
    assert [event.event_type for event in restored_events] == [
        ExecutionEventType.ATTEMPT_STARTED,
        ExecutionEventType.ATTEMPT_SUCCEEDED,
    ]
    assert [event.id for event in restored_events] == [
        EventId("event-started"),
        EventId("event-succeeded"),
    ]


def test_finish_rolls_back_state_when_event_persistence_fails(
    database,
    repositories,
    service,
    execution_request,
):
    """A failed terminal-event write rolls back all finish changes."""
    execution_id = ExecutionId("execution-rollback")
    attempt_id = ExecutionAttemptId("attempt-rollback")
    base_time = datetime(2026, 12, 25, tzinfo=UTC)

    service.create(execution_id, INITIATED_BY, execution_request, base_time)
    service.attach_initial_attempt(
        execution_id,
        attempt_id,
        base_time + timedelta(seconds=1),
    )
    service.start(
        execution_id,
        EventId("event-rollback-started"),
        base_time + timedelta(seconds=2),
    )

    event_repository = repositories[2]
    original_save = event_repository.save

    def fail_on_terminal_event(event):
        if event.event_type == ExecutionEventType.ATTEMPT_SUCCEEDED:
            raise RuntimeError("Simulated event persistence failure.")
        original_save(event)

    event_repository.save = fail_on_terminal_event

    with pytest.raises(RuntimeError, match="Simulated event persistence failure"):
        service.finish(
            execution_id,
            AttemptStatus.SUCCEEDED,
            EventId("event-rollback-succeeded"),
            base_time + timedelta(seconds=3),
        )

    event_repository.save = original_save

    execution_repository, attempt_repository, *_ = repositories

    with SQLiteUnitOfWork(database)():
        persisted_execution = execution_repository.get(execution_id)
        persisted_attempts = attempt_repository.list_by_execution(execution_id)
        persisted_events = event_repository.list_by_execution(execution_id)

    assert persisted_execution is not None
    assert persisted_execution.status == ExecutionStatus.RUNNING
    assert persisted_attempts[0].status == AttemptStatus.RUNNING
    assert len(persisted_events) == 1
    assert persisted_events[0].event_type == ExecutionEventType.ATTEMPT_STARTED


def test_recovery_persists_new_attempt_and_preserves_history(
    database,
    repositories,
    service,
    execution_request,
):
    """Recovery preserves the interrupted execution and creates a linked one."""
    execution_id = ExecutionId("execution-recovery")
    new_execution_id = ExecutionId("execution-recovered")
    first_attempt_id = ExecutionAttemptId("attempt-first")
    recovered_attempt_id = ExecutionAttemptId("attempt-recovered")
    base_time = datetime(2026, 12, 25, tzinfo=UTC)

    service.create(execution_id, INITIATED_BY, execution_request, base_time)
    service.attach_initial_attempt(
        execution_id,
        first_attempt_id,
        base_time + timedelta(seconds=1),
    )
    service.start(
        execution_id,
        EventId("event-recovery-started"),
        base_time + timedelta(seconds=2),
    )
    service.finish(
        execution_id,
        AttemptStatus.INTERRUPTED,
        EventId("event-recovery-interrupted"),
        base_time + timedelta(seconds=3),
    )

    recovered_execution, recovered_attempt = service.recover(
        execution_id,
        first_attempt_id,
        new_execution_id,
        recovered_attempt_id,
        base_time + timedelta(seconds=4),
    )

    assert recovered_execution.id == new_execution_id
    assert recovered_execution.recovered_from_execution_id == execution_id
    assert recovered_execution.status == ExecutionStatus.PENDING
    assert recovered_execution.current_attempt_id == recovered_attempt_id
    assert recovered_attempt.execution_id == new_execution_id
    assert recovered_attempt.attempt_number == 1
    assert recovered_attempt.status == AttemptStatus.PENDING
    assert recovered_attempt.recovered_from_attempt_id is None

    execution_repository, attempt_repository, event_repository, *_ = repositories

    with SQLiteUnitOfWork(database)():
        original_execution = execution_repository.get(execution_id)
        persisted_execution = execution_repository.get(new_execution_id)
        original_attempts = attempt_repository.list_by_execution(execution_id)
        persisted_attempts = attempt_repository.list_by_execution(new_execution_id)
        original_events = event_repository.list_by_execution(execution_id)

    assert original_execution is not None
    assert original_execution.status == ExecutionStatus.INTERRUPTED
    assert original_execution.current_attempt_id == first_attempt_id
    assert persisted_execution == recovered_execution
    assert len(original_attempts) == 1
    assert original_attempts[0].status == AttemptStatus.INTERRUPTED
    assert persisted_attempts == [recovered_attempt]
    assert [event.sequence for event in original_events] == [1, 2]
    assert original_events[1].event_type == ExecutionEventType.ATTEMPT_INTERRUPTED


def test_recovery_rolls_back_new_attempt_when_execution_persistence_fails(
    database,
    repositories,
    service,
    execution_request,
    monkeypatch,
):
    """A failed new execution persistence rolls back the newly inserted attempt."""
    execution_id = ExecutionId("execution-recovery-save-rollback")
    new_execution_id = ExecutionId("execution-save-rollback-recovered")
    first_attempt_id = ExecutionAttemptId("attempt-save-rollback-first")
    recovered_attempt_id = ExecutionAttemptId("attempt-save-rollback-recovered")
    base_time = datetime(2026, 12, 25, tzinfo=UTC)

    service.create(execution_id, INITIATED_BY, execution_request, base_time)
    service.attach_initial_attempt(
        execution_id,
        first_attempt_id,
        base_time + timedelta(seconds=1),
    )
    service.start(
        execution_id,
        EventId("event-save-rollback-started"),
        base_time + timedelta(seconds=2),
    )
    service.finish(
        execution_id,
        AttemptStatus.INTERRUPTED,
        EventId("event-save-rollback-interrupted"),
        base_time + timedelta(seconds=3),
    )

    execution_repository, attempt_repository, event_repository, *_ = repositories
    original_save = execution_repository.save

    def fail_on_recovery_update(execution):
        if execution.id == new_execution_id and (
            execution.current_attempt_id == recovered_attempt_id
        ):
            raise RuntimeError("Simulated execution persistence failure.")
        original_save(execution)

    monkeypatch.setattr(execution_repository, "save", fail_on_recovery_update)

    with pytest.raises(
        RuntimeError,
        match="Simulated execution persistence failure",
    ):
        service.recover(
            execution_id,
            first_attempt_id,
            new_execution_id,
            recovered_attempt_id,
            base_time + timedelta(seconds=4),
        )

    with SQLiteUnitOfWork(database)():
        persisted_execution = execution_repository.get(execution_id)
        persisted_attempts = attempt_repository.list_by_execution(execution_id)
        persisted_events = event_repository.list_by_execution(execution_id)
        persisted_recovered_execution = execution_repository.get(new_execution_id)

    assert persisted_recovered_execution is None
    assert persisted_execution is not None
    assert persisted_execution.status == ExecutionStatus.INTERRUPTED
    assert persisted_execution.current_attempt_id == first_attempt_id

    assert len(persisted_attempts) == 1
    assert persisted_attempts[0].id == first_attempt_id
    assert persisted_attempts[0].status == AttemptStatus.INTERRUPTED

    assert len(persisted_events) == 2
    assert [event.sequence for event in persisted_events] == [1, 2]
    assert persisted_events[-1].event_type == ExecutionEventType.ATTEMPT_INTERRUPTED


def test_recovery_and_start_persist_atomically(
    database,
    repositories,
    service,
    execution_request,
):
    """Recovery creates and starts the new attempt in one transaction."""
    execution_id = ExecutionId("execution-atomic-recovery")
    new_execution_id = ExecutionId("execution-atomic-recovered")
    first_attempt_id = ExecutionAttemptId("attempt-atomic-first")
    recovered_attempt_id = ExecutionAttemptId("attempt-atomic-recovered")
    base_time = datetime(2026, 12, 25, tzinfo=UTC)

    service.create(execution_id, INITIATED_BY, execution_request, base_time)
    service.attach_initial_attempt(
        execution_id,
        first_attempt_id,
        base_time + timedelta(seconds=1),
    )
    service.start(
        execution_id,
        EventId("event-atomic-started"),
        base_time + timedelta(seconds=2),
    )
    service.finish(
        execution_id,
        AttemptStatus.INTERRUPTED,
        EventId("event-atomic-interrupted"),
        base_time + timedelta(seconds=3),
    )

    recovered_execution, recovered_attempt = service.recover_and_start(
        execution_id,
        first_attempt_id,
        new_execution_id,
        recovered_attempt_id,
        EventId("event-atomic-recovered-started"),
        base_time + timedelta(seconds=4),
        base_time + timedelta(seconds=5),
    )

    execution_repository, attempt_repository, event_repository, *_ = repositories

    with SQLiteUnitOfWork(database)():
        original_execution = execution_repository.get(execution_id)
        persisted_execution = execution_repository.get(new_execution_id)
        original_attempts = attempt_repository.list_by_execution(execution_id)
        persisted_attempts = attempt_repository.list_by_execution(new_execution_id)
        original_events = event_repository.list_by_execution(execution_id)
        recovered_events = event_repository.list_by_execution(new_execution_id)

    assert original_execution is not None
    assert original_execution.status == ExecutionStatus.INTERRUPTED
    assert original_execution.current_attempt_id == first_attempt_id

    assert persisted_execution == recovered_execution
    assert persisted_execution.id == new_execution_id
    assert persisted_execution.recovered_from_execution_id == execution_id
    assert persisted_execution.status == ExecutionStatus.RUNNING
    assert persisted_execution.current_attempt_id == recovered_attempt_id

    assert recovered_attempt.id == recovered_attempt_id
    assert recovered_attempt.execution_id == new_execution_id
    assert recovered_attempt.attempt_number == 1
    assert recovered_attempt.status == AttemptStatus.RUNNING
    assert recovered_attempt.recovered_from_attempt_id is None

    assert len(original_attempts) == 1
    assert original_attempts[0].id == first_attempt_id
    assert original_attempts[0].status == AttemptStatus.INTERRUPTED

    assert len(persisted_attempts) == 1
    assert persisted_attempts[0] == recovered_attempt

    assert len(original_events) == 2
    assert [event.sequence for event in original_events] == [1, 2]
    assert original_events[-1].event_type == ExecutionEventType.ATTEMPT_INTERRUPTED

    assert len(recovered_events) == 1
    assert recovered_events[0].sequence == 1
    assert recovered_events[0].event_type == ExecutionEventType.ATTEMPT_STARTED
    assert recovered_events[0].attempt_id == recovered_attempt_id


def test_recovery_and_start_rolls_back_when_started_event_persistence_fails(
    database,
    repositories,
    service,
    execution_request,
):
    """A failed start event must roll back the entire recovery transaction."""
    execution_id = ExecutionId("execution-recovery-rollback")
    new_execution_id = ExecutionId("execution-recovery-rollback-recovered")
    first_attempt_id = ExecutionAttemptId("attempt-rollback-first")
    recovered_attempt_id = ExecutionAttemptId("attempt-rollback-recovered")
    base_time = datetime(2026, 12, 25, tzinfo=UTC)

    service.create(execution_id, INITIATED_BY, execution_request, base_time)
    service.attach_initial_attempt(
        execution_id,
        first_attempt_id,
        base_time + timedelta(seconds=1),
    )
    service.start(
        execution_id,
        EventId("event-rollback-started"),
        base_time + timedelta(seconds=2),
    )
    service.finish(
        execution_id,
        AttemptStatus.INTERRUPTED,
        EventId("event-rollback-interrupted"),
        base_time + timedelta(seconds=3),
    )

    event_repository = repositories[2]
    original_save = event_repository.save

    def fail_on_started_event(event):
        if event.event_type == ExecutionEventType.ATTEMPT_STARTED:
            raise RuntimeError("Simulated started event persistence failure.")
        original_save(event)

    event_repository.save = fail_on_started_event

    try:
        with pytest.raises(
            RuntimeError,
            match="Simulated started event persistence failure",
        ):
            service.recover_and_start(
                execution_id,
                first_attempt_id,
                new_execution_id,
                recovered_attempt_id,
                EventId("event-rollback-recovered-started"),
                base_time + timedelta(seconds=4),
                base_time + timedelta(seconds=5),
            )
    finally:
        event_repository.save = original_save

    execution_repository, attempt_repository, *_ = repositories

    with SQLiteUnitOfWork(database)():
        persisted_execution = execution_repository.get(execution_id)
        persisted_attempts = attempt_repository.list_by_execution(execution_id)
        persisted_events = event_repository.list_by_execution(execution_id)
        persisted_recovered_execution = execution_repository.get(new_execution_id)
        recovered_attempts = attempt_repository.list_by_execution(new_execution_id)
        recovered_events = event_repository.list_by_execution(new_execution_id)

    assert persisted_execution is not None
    assert persisted_execution.status == ExecutionStatus.INTERRUPTED
    assert persisted_execution.current_attempt_id == first_attempt_id

    assert len(persisted_attempts) == 1
    assert persisted_attempts[0].id == first_attempt_id
    assert persisted_attempts[0].status == AttemptStatus.INTERRUPTED

    assert len(persisted_events) == 2
    assert [event.sequence for event in persisted_events] == [1, 2]
    assert persisted_events[-1].event_type == ExecutionEventType.ATTEMPT_INTERRUPTED

    assert persisted_recovered_execution is None
    assert recovered_attempts == []
    assert recovered_events == []


@pytest.mark.parametrize("failure_point", ["attempt", "started_event"])
def test_create_and_start_rolls_back_on_persistence_failure(
    database,
    repositories,
    service,
    execution_request,
    failure_point,
):
    """A failed initial start must leave no partial lifecycle records."""
    execution_id = ExecutionId(f"execution-create-rollback-{failure_point}")
    attempt_id = ExecutionAttemptId(f"attempt-create-rollback-{failure_point}")
    base_time = datetime(2026, 12, 25, tzinfo=UTC)

    execution_repository, attempt_repository, event_repository, *_ = repositories

    if failure_point == "attempt":
        original_save = attempt_repository.save

        def fail_attempt_save(attempt):
            raise RuntimeError("Simulated attempt persistence failure.")

        attempt_repository.save = fail_attempt_save
        expected_error = "Simulated attempt persistence failure"
    else:
        original_save = event_repository.save

        def fail_event_save(event):
            if event.event_type == ExecutionEventType.ATTEMPT_STARTED:
                raise RuntimeError("Simulated start event persistence failure.")
            original_save(event)

        event_repository.save = fail_event_save
        expected_error = "Simulated start event persistence failure"

    try:
        with pytest.raises(RuntimeError, match=expected_error):
            service.create_and_start(
                execution_id,
                INITIATED_BY,
                execution_request,
                attempt_id,
                EventId(f"event-create-rollback-{failure_point}"),
                base_time,
                base_time + timedelta(seconds=1),
            )
    finally:
        if failure_point == "attempt":
            attempt_repository.save = original_save
        else:
            event_repository.save = original_save

    with SQLiteUnitOfWork(database)():
        persisted_execution = execution_repository.get(execution_id)
        persisted_attempts = attempt_repository.list_by_execution(execution_id)
        persisted_events = event_repository.list_by_execution(execution_id)

    assert persisted_execution is None
    assert persisted_attempts == []
    assert persisted_events == []


def test_concurrent_recovery_creates_independent_executions(
    database,
    repositories,
    service,
    execution_request,
):
    """Concurrent recoveries create independent executions linked to the original."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    execution_id = ExecutionId("execution-concurrent-recovery")
    first_attempt_id = ExecutionAttemptId("attempt-concurrent-first")
    base_time = datetime(2026, 12, 25, tzinfo=UTC)

    service.create(execution_id, INITIATED_BY, execution_request, base_time)
    service.attach_initial_attempt(
        execution_id,
        first_attempt_id,
        base_time + timedelta(seconds=1),
    )
    service.start(
        execution_id,
        EventId("event-concurrent-started"),
        base_time + timedelta(seconds=2),
    )
    service.finish(
        execution_id,
        AttemptStatus.INTERRUPTED,
        EventId("event-concurrent-interrupted"),
        base_time + timedelta(seconds=3),
    )

    barrier = Barrier(2)

    def recover(number: int):
        new_execution_id = ExecutionId(f"execution-concurrent-{number}")
        new_attempt_id = ExecutionAttemptId(f"attempt-concurrent-{number}")
        barrier.wait()

        return service.recover_and_start(
            execution_id,
            first_attempt_id,
            new_execution_id,
            new_attempt_id,
            EventId(f"event-concurrent-recovered-{number}"),
            base_time + timedelta(seconds=4),
            base_time + timedelta(seconds=5),
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(recover, number) for number in (1, 2)]
        results = [future.result() for future in futures]

    execution_repository, attempt_repository, event_repository, *_ = repositories

    with SQLiteUnitOfWork(database)():
        original = execution_repository.get(execution_id)
        original_attempts = attempt_repository.list_by_execution(execution_id)
        original_events = event_repository.list_by_execution(execution_id)

        recovered_executions = [
            execution_repository.get(ExecutionId(f"execution-concurrent-{number}"))
            for number in (1, 2)
        ]
        recovered_attempts = [
            attempt_repository.list_by_execution(
                ExecutionId(f"execution-concurrent-{number}")
            )
            for number in (1, 2)
        ]
        recovered_events = [
            event_repository.list_by_execution(
                ExecutionId(f"execution-concurrent-{number}")
            )
            for number in (1, 2)
        ]

    assert original is not None
    assert original.status == ExecutionStatus.INTERRUPTED
    assert original.current_attempt_id == first_attempt_id

    assert len(original_attempts) == 1
    assert original_attempts[0].status == AttemptStatus.INTERRUPTED

    assert len(original_events) == 2
    assert original_events[-1].event_type == ExecutionEventType.ATTEMPT_INTERRUPTED

    assert len(results) == 2
    assert all(execution is not None for execution in recovered_executions)

    for number, execution in enumerate(recovered_executions, start=1):
        assert execution is not None
        assert execution.id == ExecutionId(f"execution-concurrent-{number}")
        assert execution.recovered_from_execution_id == execution_id
        assert execution.status == ExecutionStatus.RUNNING

    for attempts in recovered_attempts:
        assert len(attempts) == 1
        assert attempts[0].attempt_number == 1
        assert attempts[0].status == AttemptStatus.RUNNING
        assert attempts[0].recovered_from_attempt_id is None

    for events in recovered_events:
        assert len(events) == 1
        assert events[0].sequence == 1
        assert events[0].event_type == ExecutionEventType.ATTEMPT_STARTED


def test_runtime_event_can_be_recorded_before_finish(
    service,
    execution_request,
):
    execution_id = ExecutionId("execution-event-first")
    attempt_id = start_running_execution(service, execution_request, execution_id)

    service.record_runtime_event(
        execution_id,
        attempt_id,
        EventId("event-output"),
        RuntimeEvent(
            event_type=ExecutionEventType.OUTPUT,
            timestamp=datetime(2026, 12, 27, 0, 2, tzinfo=UTC),
            payload={"message": "output"},
        ),
    )

    execution, attempt = service.finish(
        execution_id,
        AttemptStatus.SUCCEEDED,
        EventId("event-finished"),
        datetime(2026, 12, 27, 0, 3, tzinfo=UTC),
    )

    assert execution.status is ExecutionStatus.SUCCEEDED
    assert attempt.status is AttemptStatus.SUCCEEDED


def test_runtime_event_after_finish_is_rejected(
    service,
    execution_request,
    repositories,
):
    execution_id = ExecutionId("execution-finish-first")
    attempt_id = start_running_execution(service, execution_request, execution_id)

    service.finish(
        execution_id,
        AttemptStatus.SUCCEEDED,
        EventId("event-finished"),
        datetime(2026, 12, 27, 0, 3, tzinfo=UTC),
    )

    with pytest.raises(ValueError, match="non-running execution"):
        service.record_runtime_event(
            execution_id,
            attempt_id,
            EventId("event-late-output"),
            RuntimeEvent(
                event_type=ExecutionEventType.OUTPUT,
                timestamp=datetime(2026, 12, 27, 0, 2, tzinfo=UTC),
                payload={"message": "late output"},
            ),
        )

    with service._unit_of_work():
        events = repositories[2].list_by_execution(execution_id)

    assert [event.event_type for event in events] == [
        ExecutionEventType.ATTEMPT_STARTED,
        ExecutionEventType.ATTEMPT_SUCCEEDED,
    ]


def test_concurrent_runtime_event_and_finish_preserve_terminal_order(
    database,
    repositories,
    service,
    execution_request,
):
    """Concurrent activity and finish operations preserve event ordering."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    execution_id = ExecutionId("execution-concurrent-event-finish")
    attempt_id = start_running_execution(service, execution_request, execution_id)
    barrier = Barrier(2)

    def record_event():
        barrier.wait()
        try:
            service.record_runtime_event(
                execution_id,
                attempt_id,
                EventId("event-concurrent-output"),
                RuntimeEvent(
                    event_type=ExecutionEventType.OUTPUT,
                    timestamp=datetime(2026, 12, 27, 0, 2, tzinfo=UTC),
                    payload={"message": "concurrent output"},
                ),
            )
            return "event-recorded"
        except ValueError:
            return "event-rejected"

    def finish_execution():
        barrier.wait()
        service.finish(
            execution_id,
            AttemptStatus.SUCCEEDED,
            EventId("event-concurrent-finished"),
            datetime(2026, 12, 27, 0, 3, tzinfo=UTC),
        )
        return "finished"

    with ThreadPoolExecutor(max_workers=2) as executor:
        event_future = executor.submit(record_event)
        finish_future = executor.submit(finish_execution)
        outcomes = [event_future.result(), finish_future.result()]

    assert "finished" in outcomes
    assert outcomes.count("event-recorded") + outcomes.count("event-rejected") == 1

    execution_repository, attempt_repository, event_repository, *_ = repositories

    with SQLiteUnitOfWork(database)():
        persisted_execution = execution_repository.get(execution_id)
        persisted_attempts = attempt_repository.list_by_execution(execution_id)
        persisted_events = event_repository.list_by_execution(execution_id)

    assert persisted_execution is not None
    assert persisted_execution.status == ExecutionStatus.SUCCEEDED
    assert len(persisted_attempts) == 1
    assert persisted_attempts[0].status == AttemptStatus.SUCCEEDED

    event_types = [event.event_type for event in persisted_events]
    assert event_types[0] == ExecutionEventType.ATTEMPT_STARTED
    assert event_types[-1] == ExecutionEventType.ATTEMPT_SUCCEEDED

    if "event-recorded" in outcomes:
        assert event_types == [
            ExecutionEventType.ATTEMPT_STARTED,
            ExecutionEventType.OUTPUT,
            ExecutionEventType.ATTEMPT_SUCCEEDED,
        ]
    else:
        assert event_types == [
            ExecutionEventType.ATTEMPT_STARTED,
            ExecutionEventType.ATTEMPT_SUCCEEDED,
        ]


def test_running_execution_cannot_be_recovered_after_database_restart(
    tmp_path,
    execution_request,
):
    """A persisted running attempt is not assumed interrupted after restart."""
    database_path = tmp_path / "restart-recovery.db"
    execution_id = ExecutionId("execution-restart-recovery")
    new_execution_id = ExecutionId("execution-restart-recovered")
    attempt_id = ExecutionAttemptId("attempt-restart-recovery")
    base_time = datetime(2026, 12, 27, tzinfo=UTC)

    database = SQLiteDatabase(database_path)
    metadata.create_all(database.engine)
    with database.engine.begin() as connection:
        connection.execute(
            principals.insert().values(
                id=INITIATED_BY,
                type="human",
                status="active",
                created_at=base_time.isoformat(),
            )
        )

    provider = database.connection_provider
    service = ExecutionLifecycleApplicationService(
        execution_repository=SQLiteExecutionRepository(provider),
        attempt_repository=SQLiteExecutionAttemptRepository(provider),
        event_repository=SQLiteExecutionEventRepository(provider),
        tool_invocation_reservation_repository=reservations.SQLiteToolInvocationReservationRepository(
            provider
        ),
        tool_invocation_reconciliation_repository=reconciliations.SQLiteToolInvocationReconciliationRepository(
            provider
        ),
        tool_invocation_snapshot_repository=snapshots.SQLiteToolInvocationSnapshotRepository(
            provider
        ),
        tool_approval_request_repository=approvals.SQLiteToolApprovalRequestRepository(
            provider
        ),
        unit_of_work=SQLiteUnitOfWork(database),
    )

    service.create_and_start(
        execution_id,
        INITIATED_BY,
        execution_request,
        attempt_id,
        EventId("event-restart-started"),
        base_time,
        base_time + timedelta(seconds=1),
    )
    database.close()

    reopened_database = SQLiteDatabase(database_path)
    try:
        reopened_database.initialize()
        provider = reopened_database.connection_provider
        execution_repository = SQLiteExecutionRepository(provider)
        attempt_repository = SQLiteExecutionAttemptRepository(provider)
        event_repository = SQLiteExecutionEventRepository(provider)

        reopened_service = ExecutionLifecycleApplicationService(
            execution_repository=execution_repository,
            attempt_repository=attempt_repository,
            tool_invocation_reservation_repository=reservations.SQLiteToolInvocationReservationRepository(
                provider
            ),
            tool_invocation_reconciliation_repository=reconciliations.SQLiteToolInvocationReconciliationRepository(
                provider
            ),
            tool_invocation_snapshot_repository=snapshots.SQLiteToolInvocationSnapshotRepository(
                provider
            ),
            tool_approval_request_repository=approvals.SQLiteToolApprovalRequestRepository(
                provider
            ),
            event_repository=event_repository,
            unit_of_work=SQLiteUnitOfWork(reopened_database),
        )

        with pytest.raises(
            ValueError,
            match="INTERRUPTED",
        ):
            reopened_service.recover_and_start(
                execution_id,
                attempt_id,
                new_execution_id,
                ExecutionAttemptId("attempt-restart-recovered"),
                EventId("event-restart-recovered"),
                base_time + timedelta(seconds=2),
                base_time + timedelta(seconds=3),
            )

        with SQLiteUnitOfWork(reopened_database)():
            persisted_execution = execution_repository.get(execution_id)
            persisted_attempts = attempt_repository.list_by_execution(execution_id)
            persisted_events = event_repository.list_by_execution(execution_id)
            recovered_execution = execution_repository.get(new_execution_id)

        assert persisted_execution is not None
        assert persisted_execution.status == ExecutionStatus.RUNNING
        assert persisted_execution.current_attempt_id == attempt_id
        assert len(persisted_attempts) == 1
        assert persisted_attempts[0].status == AttemptStatus.RUNNING
        assert len(persisted_events) == 1
        assert persisted_events[0].event_type == ExecutionEventType.ATTEMPT_STARTED
        assert recovered_execution is None
    finally:
        reopened_database.close()


def test_interrupted_execution_can_be_recovered_after_database_restart(
    tmp_path,
    execution_request,
):
    """An explicitly interrupted execution can produce a linked execution."""
    database_path = tmp_path / "interrupted-recovery.db"
    execution_id = ExecutionId("execution-interrupted-recovery")
    new_execution_id = ExecutionId("execution-interrupted-recovered")
    attempt_id = ExecutionAttemptId("attempt-interrupted-recovery")
    recovered_attempt_id = ExecutionAttemptId("attempt-recovered")
    base_time = datetime(2026, 12, 27, tzinfo=UTC)

    database = SQLiteDatabase(database_path)
    metadata.create_all(database.engine)
    with database.engine.begin() as connection:
        connection.execute(
            principals.insert().values(
                id=INITIATED_BY,
                type="human",
                status="active",
                created_at=base_time.isoformat(),
            )
        )

    provider = database.connection_provider
    service = ExecutionLifecycleApplicationService(
        execution_repository=SQLiteExecutionRepository(provider),
        attempt_repository=SQLiteExecutionAttemptRepository(provider),
        tool_invocation_reservation_repository=reservations.SQLiteToolInvocationReservationRepository(
            provider
        ),
        tool_invocation_reconciliation_repository=reconciliations.SQLiteToolInvocationReconciliationRepository(
            provider
        ),
        tool_invocation_snapshot_repository=snapshots.SQLiteToolInvocationSnapshotRepository(
            provider
        ),
        tool_approval_request_repository=approvals.SQLiteToolApprovalRequestRepository(
            provider
        ),
        event_repository=SQLiteExecutionEventRepository(provider),
        unit_of_work=SQLiteUnitOfWork(database),
    )

    service.create_and_start(
        execution_id,
        INITIATED_BY,
        execution_request,
        attempt_id,
        EventId("event-interrupted-started"),
        base_time,
        base_time + timedelta(seconds=1),
    )

    service.finish(
        execution_id,
        AttemptStatus.INTERRUPTED,
        EventId("event-interrupted"),
        base_time + timedelta(seconds=2),
    )
    database.close()

    reopened_database = SQLiteDatabase(database_path)
    try:
        reopened_database.initialize()
        provider = reopened_database.connection_provider
        execution_repository = SQLiteExecutionRepository(provider)
        attempt_repository = SQLiteExecutionAttemptRepository(provider)
        event_repository = SQLiteExecutionEventRepository(provider)

        reopened_service = ExecutionLifecycleApplicationService(
            execution_repository=execution_repository,
            attempt_repository=attempt_repository,
            tool_invocation_reservation_repository=reservations.SQLiteToolInvocationReservationRepository(
                provider
            ),
            tool_invocation_reconciliation_repository=reconciliations.SQLiteToolInvocationReconciliationRepository(
                provider
            ),
            tool_invocation_snapshot_repository=snapshots.SQLiteToolInvocationSnapshotRepository(
                provider
            ),
            tool_approval_request_repository=approvals.SQLiteToolApprovalRequestRepository(
                provider
            ),
            event_repository=event_repository,
            unit_of_work=SQLiteUnitOfWork(reopened_database),
        )

        recovered_execution, recovered_attempt = reopened_service.recover_and_start(
            execution_id,
            attempt_id,
            new_execution_id,
            recovered_attempt_id,
            EventId("event-recovery-started"),
            base_time + timedelta(seconds=3),
            base_time + timedelta(seconds=4),
        )

        assert recovered_execution.id == new_execution_id
        assert recovered_execution.recovered_from_execution_id == execution_id
        assert recovered_execution.status == ExecutionStatus.RUNNING
        assert recovered_execution.current_attempt_id == recovered_attempt_id

        assert recovered_attempt.execution_id == new_execution_id
        assert recovered_attempt.status == AttemptStatus.RUNNING
        assert recovered_attempt.attempt_number == 1
        assert recovered_attempt.recovered_from_attempt_id is None

        with SQLiteUnitOfWork(reopened_database)():
            original_execution = execution_repository.get(execution_id)
            persisted_recovered_execution = execution_repository.get(new_execution_id)
            original_attempts = attempt_repository.list_by_execution(execution_id)
            recovered_attempts = attempt_repository.list_by_execution(new_execution_id)
            original_events = event_repository.list_by_execution(execution_id)
            recovered_events = event_repository.list_by_execution(new_execution_id)

        assert original_execution is not None
        assert original_execution.status == ExecutionStatus.INTERRUPTED
        assert original_execution.current_attempt_id == attempt_id
        assert persisted_recovered_execution == recovered_execution

        assert len(original_attempts) == 1
        assert original_attempts[0].status == AttemptStatus.INTERRUPTED
        assert recovered_attempts == [recovered_attempt]

        assert [event.event_type for event in original_events] == [
            ExecutionEventType.ATTEMPT_STARTED,
            ExecutionEventType.ATTEMPT_INTERRUPTED,
        ]
        assert [event.event_type for event in recovered_events] == [
            ExecutionEventType.ATTEMPT_STARTED,
        ]
        assert recovered_events[0].sequence == 1
        assert recovered_events[0].attempt_id == recovered_attempt_id
    finally:
        reopened_database.close()


def test_execution_scoped_tool_invocation_persists_audited_events(
    service,
    execution_request,
    repositories,
):
    """Tool invocation persists sanitized events through the real lifecycle."""
    execution_id = ExecutionId("execution-tool-invocation")
    attempt_id = start_running_execution(service, execution_request, execution_id)

    created_at = datetime(2026, 12, 27, tzinfo=UTC)
    agent_revision = AgentRevision(
        id=AgentRevisionId("agent-revision-1"),
        agent_id="agent-1",
        revision_number=1,
        name="Research Agent",
        runtime_id="runtime-1",
        model_config_snapshot_id="model-config-1",
        configuration={},
        created_at=created_at,
    )

    class FakeGateway:
        def __init__(self):
            self.invocations = []

        def invoke(self, revision, invocation):
            self.invocations.append((revision, invocation))
            return FrozenObject(())

        def evaluate(self, revision, invocation):
            return ToolAuthorizationResult(
                tool=None,
                decision=AuthorizationDecision(
                    outcome=AuthorizationOutcome.ALLOW,
                    reason="Test authorization allowed.",
                ),
            )

    gateway = FakeGateway()
    event_ids = iter(
        (
            EventId("event-tool-call"),
            EventId("event-tool-result"),
        )
    )

    invoker = ExecutionScopedToolInvoker(
        execution_id=execution_id,
        attempt_id=attempt_id,
        agent_revision=agent_revision,
        gateway=gateway,
        lifecycle=service,
        event_id_factory=lambda: next(event_ids),
        invocation_id_factory=lambda: ToolInvocationId("tool-invocation-1"),
        correlation_id_factory=lambda: CorrelationId("correlation-1"),
        clock=lambda: datetime(2026, 12, 27, 0, 2, tzinfo=UTC),
    )

    invocation = ToolInvocation(
        execution_id=execution_id,
        tool_id="filesystem",
        operation="read",
        arguments={
            "path": "private/report.txt",
            "secret": "sensitive-value",
        },
    )

    result = invoker.invoke(invocation)

    assert result == FrozenObject(())
    assert gateway.invocations == [(agent_revision, invocation)]

    with service._unit_of_work():
        events = repositories[2].list_by_execution(execution_id)

    assert [event.sequence for event in events] == [1, 2, 3]
    assert [event.event_type for event in events] == [
        ExecutionEventType.ATTEMPT_STARTED,
        ExecutionEventType.TOOL_CALL,
        ExecutionEventType.TOOL_RESULT,
    ]

    call_payload = thaw_json(events[1].payload)
    result_payload = thaw_json(events[2].payload)

    assert call_payload == {
        "tool_id": "filesystem",
        "operation": "read",
    }
    assert result_payload == {
        "tool_id": "filesystem",
        "operation": "read",
        "status": "succeeded",
    }

    for payload in (call_payload, result_payload):
        assert "private/report.txt" not in str(payload)
        assert "sensitive-value" not in str(payload)


def test_finished_execution_cannot_dispatch_tool(
    service,
    execution_request,
):
    execution_id = ExecutionId("execution-finished-tool")
    attempt_id = start_running_execution(service, execution_request, execution_id)

    service.finish(
        execution_id,
        AttemptStatus.SUCCEEDED,
        EventId("event-finished"),
        datetime(2026, 12, 27, 0, 3, tzinfo=UTC),
    )

    class FakeGateway:
        def __init__(self):
            self.invocations = []

        def invoke(self, revision, invocation):
            self.invocations.append(invocation)
            return FrozenObject(())

        def evaluate(self, revision, invocation):
            return ToolAuthorizationResult(
                tool=None,
                decision=AuthorizationDecision(
                    outcome=AuthorizationOutcome.ALLOW,
                    reason="Test authorization allowed.",
                ),
            )

    gateway = FakeGateway()

    invoker = ExecutionScopedToolInvoker(
        execution_id=execution_id,
        attempt_id=attempt_id,
        agent_revision=AgentRevision(
            id="agent-revision-1",
            agent_id="agent-1",
            revision_number=1,
            name="Research Agent",
            runtime_id="runtime-1",
            model_config_snapshot_id="model-config-1",
            configuration={},
            created_at=datetime(2026, 12, 27, tzinfo=UTC),
        ),
        gateway=gateway,
        lifecycle=service,
        event_id_factory=lambda: EventId("event-tool-call"),
        invocation_id_factory=lambda: ToolInvocationId("tool-invocation-finished"),
        correlation_id_factory=lambda: CorrelationId("correlation-finished"),
        clock=lambda: datetime(2026, 12, 27, 0, 4, tzinfo=UTC),
    )

    with pytest.raises(ValueError, match="non-running execution"):
        invoker.invoke(
            ToolInvocation(
                execution_id=execution_id,
                tool_id="filesystem",
                operation="read",
                arguments={"path": "report.txt"},
            )
        )

    assert gateway.invocations == []

    with service._unit_of_work():
        events = service._events.list_by_execution(execution_id)

    assert [event.event_type for event in events] == [
        ExecutionEventType.ATTEMPT_STARTED,
        ExecutionEventType.ATTEMPT_SUCCEEDED,
    ]


def test_stale_attempt_cannot_dispatch_tool_after_recovery(
    service,
    execution_request,
    repositories,
):
    """An invoker from the interrupted execution cannot execute tools."""
    execution_id = ExecutionId("execution-stale-tool")
    old_attempt_id = start_running_execution(
        service,
        execution_request,
        execution_id,
    )

    service.finish(
        execution_id,
        AttemptStatus.INTERRUPTED,
        EventId("event-interrupted"),
        datetime(2026, 12, 27, 0, 2, tzinfo=UTC),
    )

    new_execution_id = ExecutionId("execution-stale-tool-recovered")
    new_attempt_id = ExecutionAttemptId("attempt-recovered")

    service.recover_and_start(
        execution_id,
        old_attempt_id,
        new_execution_id,
        new_attempt_id,
        EventId("event-recovered"),
        datetime(2026, 12, 27, 0, 3, tzinfo=UTC),
        datetime(2026, 12, 27, 0, 4, tzinfo=UTC),
    )

    class FakeGateway:
        def __init__(self):
            self.invocations = []

        def invoke(self, revision, invocation):
            self.invocations.append(invocation)
            return FrozenObject(())

        def evaluate(self, revision, invocation):
            return ToolAuthorizationResult(
                tool=None,
                decision=AuthorizationDecision(
                    outcome=AuthorizationOutcome.ALLOW,
                    reason="Test authorization allowed.",
                ),
            )

    gateway = FakeGateway()

    old_invoker = ExecutionScopedToolInvoker(
        execution_id=execution_id,
        attempt_id=old_attempt_id,
        agent_revision=AgentRevision(
            id="agent-revision-1",
            agent_id="agent-1",
            revision_number=1,
            name="Research Agent",
            runtime_id="runtime-1",
            model_config_snapshot_id="model-config-1",
            configuration={},
            created_at=datetime(2026, 12, 27, tzinfo=UTC),
        ),
        gateway=gateway,
        lifecycle=service,
        event_id_factory=lambda: EventId("event-stale-tool-call"),
        invocation_id_factory=lambda: ToolInvocationId("tool-invocation-stale"),
        correlation_id_factory=lambda: CorrelationId("correlation-stale"),
        clock=lambda: datetime(2026, 12, 27, 0, 4, tzinfo=UTC),
    )

    with pytest.raises(ValueError, match="non-running execution"):
        old_invoker.invoke(
            ToolInvocation(
                execution_id=execution_id,
                tool_id="filesystem",
                operation="read",
                arguments={"path": "report.txt"},
            )
        )

    assert gateway.invocations == []

    with service._unit_of_work():
        original_execution = repositories[0].get(execution_id)
        recovered_execution = repositories[0].get(new_execution_id)
        original_attempts = repositories[1].list_by_execution(execution_id)
        recovered_attempts = repositories[1].list_by_execution(new_execution_id)
        original_events = repositories[2].list_by_execution(execution_id)
        recovered_events = repositories[2].list_by_execution(new_execution_id)

    assert original_execution is not None
    assert original_execution.status == ExecutionStatus.INTERRUPTED
    assert original_execution.current_attempt_id == old_attempt_id

    assert recovered_execution is not None
    assert recovered_execution.status == ExecutionStatus.RUNNING
    assert recovered_execution.current_attempt_id == new_attempt_id
    assert recovered_execution.recovered_from_execution_id == execution_id

    assert len(original_attempts) == 1
    assert original_attempts[0].status is AttemptStatus.INTERRUPTED

    assert len(recovered_attempts) == 1
    assert recovered_attempts[0].status is AttemptStatus.RUNNING
    assert recovered_attempts[0].attempt_number == 1
    assert recovered_attempts[0].recovered_from_attempt_id is None

    assert [event.event_type for event in original_events] == [
        ExecutionEventType.ATTEMPT_STARTED,
        ExecutionEventType.ATTEMPT_INTERRUPTED,
    ]
    assert [event.event_type for event in recovered_events] == [
        ExecutionEventType.ATTEMPT_STARTED,
    ]


def test_finish_rejects_unresolved_tool_invocation(
    database, repositories, service, execution_request
) -> None:
    """An unresolved tool invocation prevents execution completion."""
    execution_id = ExecutionId("execution-unresolved-finish")
    attempt_id = ExecutionAttemptId("attempt-unresolved-finish")
    timestamp = datetime(2026, 12, 27, tzinfo=UTC)

    service.create_and_start(
        execution_id,
        INITIATED_BY,
        execution_request,
        attempt_id,
        EventId("event-started-unresolved-finish"),
        timestamp,
        timestamp,
    )

    reserve_unresolved_tool_invocation(
        database,
        repositories,
        execution_id,
        attempt_id,
    )

    with pytest.raises(ValueError, match="tool invocations remain unresolved"):
        service.finish(
            execution_id,
            attempt_id,
            AttemptStatus.SUCCEEDED,
            EventId("event-finished-unresolved"),
            timestamp,
        )

    with SQLiteUnitOfWork(database)():
        execution = repositories[0].get(execution_id)
        attempts = repositories[1].list_by_execution(execution_id)

    assert execution is not None
    assert execution.status == ExecutionStatus.RUNNING
    assert len(attempts) == 1
    assert attempts[0].status == AttemptStatus.RUNNING


def test_recover_rejects_unresolved_tool_invocation(
    database,
    repositories,
    service,
    execution_request,
) -> None:
    """An unresolved tool invocation prevents recovery."""
    execution_id = ExecutionId("execution-unresolved-recovery")
    new_execution_id = ExecutionId("execution-unresolved-recovery-child")
    attempt_id = ExecutionAttemptId("attempt-unresolved-recovery")
    timestamp = datetime(2026, 12, 27, tzinfo=UTC)

    service.create_and_start(
        execution_id,
        INITIATED_BY,
        execution_request,
        attempt_id,
        EventId("event-started-unresolved-recovery"),
        timestamp,
        timestamp,
    )

    reserve_unresolved_tool_invocation(
        database,
        repositories,
        execution_id,
        attempt_id,
    )

    service.finish(
        execution_id,
        AttemptStatus.INTERRUPTED,
        EventId("event-interrupted-unresolved"),
        timestamp + timedelta(seconds=3),
    )

    with pytest.raises(
        ValueError,
        match="tool invocations remain unresolved",
    ):
        service.recover(
            execution_id,
            attempt_id,
            new_execution_id,
            ExecutionAttemptId("attempt-recovered-unresolved"),
            timestamp + timedelta(seconds=4),
        )

    with SQLiteUnitOfWork(database)():
        execution = repositories[0].get(execution_id)
        attempts = repositories[1].list_by_execution(execution_id)
        recovered_execution = repositories[0].get(new_execution_id)

    assert execution is not None
    assert execution.status == ExecutionStatus.INTERRUPTED
    assert len(attempts) == 1
    assert attempts[0].status == AttemptStatus.INTERRUPTED
    assert recovered_execution is None


def test_recover_and_start_rejects_unresolved_tool_invocation(
    database,
    repositories,
    service,
    execution_request,
) -> None:
    """An unresolved tool invocation prevents recovery and restart."""
    execution_id = ExecutionId("execution-unresolved-restart")
    new_execution_id = ExecutionId("execution-unresolved-restart-child")
    attempt_id = ExecutionAttemptId("attempt-unresolved-restart")
    timestamp = datetime(2026, 12, 27, tzinfo=UTC)

    service.create_and_start(
        execution_id,
        INITIATED_BY,
        execution_request,
        attempt_id,
        EventId("event-started-unresolved-restart"),
        timestamp,
        timestamp,
    )

    reserve_unresolved_tool_invocation(
        database,
        repositories,
        execution_id,
        attempt_id,
    )

    service.finish(
        execution_id,
        AttemptStatus.INTERRUPTED,
        EventId("event-interrupted-unresolved-restart"),
        timestamp + timedelta(seconds=3),
    )

    with pytest.raises(
        ValueError,
        match="tool invocations remain unresolved",
    ):
        service.recover_and_start(
            execution_id,
            attempt_id,
            new_execution_id,
            ExecutionAttemptId("attempt-restarted-unresolved"),
            EventId("event-restarted-unresolved"),
            timestamp + timedelta(seconds=4),
            timestamp + timedelta(seconds=5),
        )

    with SQLiteUnitOfWork(database)():
        execution = repositories[0].get(execution_id)
        attempts = repositories[1].list_by_execution(execution_id)
        recovered_execution = repositories[0].get(new_execution_id)
        recovered_attempts = repositories[1].list_by_execution(new_execution_id)

    assert execution is not None
    assert execution.status == ExecutionStatus.INTERRUPTED
    assert len(attempts) == 1
    assert attempts[0].status == AttemptStatus.INTERRUPTED
    assert recovered_execution is None
    assert recovered_attempts == []


@pytest.mark.parametrize(
    "status",
    [ToolInvocationStatus.SUCCEEDED, ToolInvocationStatus.FAILED],
)
def test_reconciles_interrupted_tool_invocation_in_sqlite(
    database,
    repositories,
    service,
    execution_request,
    status,
):
    """Persist reconciliation and resolve its reservation atomically."""
    execution_id = ExecutionId("execution-reconciliation")
    attempt_id = start_running_execution(
        service,
        execution_request,
        execution_id,
    )
    reservation_id = "invocation-reconciliation"
    timestamp = datetime(2026, 12, 27, 0, 2, tzinfo=UTC)

    reserve_unresolved_tool_invocation(
        database,
        repositories,
        execution_id,
        attempt_id,
        reservation_id,
    )

    service.finish(
        execution_id,
        AttemptStatus.INTERRUPTED,
        EventId("event-reconciliation-interrupted"),
        timestamp,
    )

    with SQLiteUnitOfWork(database)():
        original_events = repositories[2].list_by_execution(execution_id)

    reconciliation = service.reconcile_tool_invocation(
        ToolInvocationId(reservation_id),
        status,
        timestamp + timedelta(seconds=1),
    )

    with SQLiteUnitOfWork(database)():
        persisted_reservation = repositories[3].get(ToolInvocationId(reservation_id))
        persisted_reconciliation = repositories[4].get(ToolInvocationId(reservation_id))
        persisted_events = repositories[2].list_by_execution(execution_id)

    assert persisted_reservation is not None
    assert persisted_reservation.status == status
    assert persisted_reconciliation == reconciliation
    assert reconciliation.status == status
    assert persisted_events == original_events

    assert [event.event_type for event in persisted_events] == [
        ExecutionEventType.ATTEMPT_STARTED,
        ExecutionEventType.ATTEMPT_INTERRUPTED,
    ]


def test_reconciliation_allows_recovery_after_confirmation(
    database,
    repositories,
    service,
    execution_request,
):
    """A reconciled invocation no longer blocks creation of a linked execution."""
    execution_id = ExecutionId("execution-reconciliation-recovery")
    new_execution_id = ExecutionId("execution-reconciliation-recovered")
    attempt_id = start_running_execution(
        service,
        execution_request,
        execution_id,
    )
    reservation_id = "invocation-reconciliation-recovery"
    timestamp = datetime(2026, 12, 27, 0, 2, tzinfo=UTC)

    reserve_unresolved_tool_invocation(
        database,
        repositories,
        execution_id,
        attempt_id,
        reservation_id,
    )

    service.finish(
        execution_id,
        AttemptStatus.INTERRUPTED,
        EventId("event-reconciliation-recovery-interrupted"),
        timestamp,
    )

    service.reconcile_tool_invocation(
        ToolInvocationId(reservation_id),
        ToolInvocationStatus.SUCCEEDED,
        timestamp + timedelta(seconds=1),
    )

    recovered_attempt_id = ExecutionAttemptId("attempt-reconciliation-recovered")
    recovered_execution, recovered_attempt = service.recover_and_start(
        execution_id,
        attempt_id,
        new_execution_id,
        recovered_attempt_id,
        EventId("event-reconciliation-recovered"),
        timestamp + timedelta(seconds=2),
        timestamp + timedelta(seconds=3),
    )

    assert recovered_execution.id == new_execution_id
    assert recovered_execution.recovered_from_execution_id == execution_id
    assert recovered_execution.status == ExecutionStatus.RUNNING
    assert recovered_execution.current_attempt_id == recovered_attempt_id

    assert recovered_attempt.execution_id == new_execution_id
    assert recovered_attempt.status == AttemptStatus.RUNNING
    assert recovered_attempt.attempt_number == 1
    assert recovered_attempt.recovered_from_attempt_id is None

    with SQLiteUnitOfWork(database)():
        original_execution = repositories[0].get(execution_id)
        original_attempts = repositories[1].list_by_execution(execution_id)
        original_events = repositories[2].list_by_execution(execution_id)
        persisted_recovered_execution = repositories[0].get(new_execution_id)
        recovered_attempts = repositories[1].list_by_execution(new_execution_id)
        recovered_events = repositories[2].list_by_execution(new_execution_id)

    assert original_execution is not None
    assert original_execution.status == ExecutionStatus.INTERRUPTED
    assert original_execution.current_attempt_id == attempt_id
    assert len(original_attempts) == 1
    assert original_attempts[0].status == AttemptStatus.INTERRUPTED
    assert [event.event_type for event in original_events] == [
        ExecutionEventType.ATTEMPT_STARTED,
        ExecutionEventType.ATTEMPT_INTERRUPTED,
    ]

    assert persisted_recovered_execution == recovered_execution
    assert recovered_attempts == [recovered_attempt]
    assert [event.event_type for event in recovered_events] == [
        ExecutionEventType.ATTEMPT_STARTED,
    ]


def test_rejects_reconciliation_for_running_execution_in_sqlite(
    database,
    repositories,
    service,
    execution_request,
):
    """A running execution cannot have an interrupted invocation reconciled."""
    execution_id = ExecutionId("execution-running-reconciliation")
    attempt_id = start_running_execution(
        service,
        execution_request,
        execution_id,
    )
    reservation_id = "invocation-running-reconciliation"

    reserve_unresolved_tool_invocation(
        database,
        repositories,
        execution_id,
        attempt_id,
        reservation_id,
    )

    with pytest.raises(ValueError, match="interrupted executions"):
        service.reconcile_tool_invocation(
            ToolInvocationId(reservation_id),
            ToolInvocationStatus.SUCCEEDED,
            datetime(2026, 12, 27, 0, 2, tzinfo=UTC),
        )

    with SQLiteUnitOfWork(database)():
        persisted_reservation = repositories[3].get(ToolInvocationId(reservation_id))
        persisted_reconciliation = repositories[4].get(ToolInvocationId(reservation_id))

    assert persisted_reservation is not None
    assert persisted_reservation.status == ToolInvocationStatus.RESERVED
    assert persisted_reconciliation is None


def test_reconciliation_rolls_back_reservation_when_record_persistence_fails(
    database,
    repositories,
    service,
    execution_request,
    monkeypatch,
):
    """A failed reconciliation insert rolls back the reservation update."""
    execution_id = ExecutionId("execution-reconciliation-rollback")
    attempt_id = start_running_execution(
        service,
        execution_request,
        execution_id,
    )
    reservation_id = "invocation-reconciliation-rollback"
    timestamp = datetime(2026, 12, 27, 0, 2, tzinfo=UTC)

    reserve_unresolved_tool_invocation(
        database,
        repositories,
        execution_id,
        attempt_id,
        reservation_id,
    )

    service.finish(
        execution_id,
        AttemptStatus.INTERRUPTED,
        EventId("event-reconciliation-rollback-interrupted"),
        timestamp,
    )

    reconciliation_repository = repositories[4]

    def fail_create(reconciliation):
        raise RuntimeError("Simulated reconciliation persistence failure.")

    monkeypatch.setattr(reconciliation_repository, "create", fail_create)

    with pytest.raises(
        RuntimeError,
        match="Simulated reconciliation persistence failure",
    ):
        service.reconcile_tool_invocation(
            ToolInvocationId(reservation_id),
            ToolInvocationStatus.SUCCEEDED,
            timestamp + timedelta(seconds=1),
        )

    with SQLiteUnitOfWork(database)():
        persisted_reservation = repositories[3].get(ToolInvocationId(reservation_id))
        persisted_reconciliation = repositories[4].get(ToolInvocationId(reservation_id))
        persisted_events = repositories[2].list_by_execution(execution_id)

    assert persisted_reservation is not None
    assert persisted_reservation.status == ToolInvocationStatus.RESERVED
    assert persisted_reconciliation is None
    assert [event.event_type for event in persisted_events] == [
        ExecutionEventType.ATTEMPT_STARTED,
        ExecutionEventType.ATTEMPT_INTERRUPTED,
    ]


def test_suspend_execution_preserves_current_attempt(
    service,
    execution_request,
):
    execution_id = ExecutionId("execution-suspend")
    attempt_id = start_running_execution(
        service,
        execution_request,
        execution_id,
    )

    suspended_execution, suspended_attempt = service.suspend(execution_id)

    assert suspended_execution.id == execution_id
    assert suspended_execution.status == ExecutionStatus.SUSPENDED
    assert suspended_execution.current_attempt_id == attempt_id

    assert suspended_attempt.id == attempt_id
    assert suspended_attempt.status == AttemptStatus.SUSPENDED
    assert suspended_attempt.started_at is not None
    assert suspended_attempt.finished_at is None


def test_resume_execution_preserves_suspended_attempt(
    service,
    execution_request,
):
    execution_id = ExecutionId("execution-resume")
    attempt_id = start_running_execution(
        service,
        execution_request,
        execution_id,
    )

    service.suspend(execution_id)

    resumed_execution, resumed_attempt = service.resume(execution_id)

    assert resumed_execution.id == execution_id
    assert resumed_execution.status == ExecutionStatus.RUNNING
    assert resumed_execution.current_attempt_id == attempt_id

    assert resumed_attempt.id == attempt_id
    assert resumed_attempt.status == AttemptStatus.RUNNING
    assert resumed_attempt.started_at is not None
    assert resumed_attempt.finished_at is None


def test_cannot_suspend_execution_twice(
    service,
    execution_request,
):
    execution_id = ExecutionId("execution-double-suspend")
    start_running_execution(service, execution_request, execution_id)

    service.suspend(execution_id)

    with pytest.raises(ValueError):
        service.suspend(execution_id)


def test_cannot_resume_running_execution(
    service,
    execution_request,
):
    execution_id = ExecutionId("execution-resume-running")
    start_running_execution(service, execution_request, execution_id)

    with pytest.raises(ValueError):
        service.resume(execution_id)
