"""Tests for the execution lifecycle application service."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest

from icm_platform.application.execution_lifecycle import (
    ExecutionLifecycleApplicationService,
    RuntimeEvent,
)
from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.execution_services import ExecutionAttemptService
from icm_platform.domain.executions import (
    AttemptStatus,
    ExecutionRequest,
    ExecutionStatus,
    WorkspaceCapture,
)
from icm_platform.domain.primitives import (
    AgentRevisionId,
    ApprovalRequestId,
    CorrelationId,
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    ModelConfigSnapshotId,
    PrincipalId,
    RuntimeId,
    TaskRevisionId,
    ToolId,
    ToolInvocationId,
)
from icm_platform.domain.tools import (
    ToolApprovalRequest,
    ToolApprovalStatus,
    ToolInvocation,
    ToolInvocationReservation,
    ToolInvocationSnapshot,
    ToolInvocationStatus,
)
from icm_platform.domain.tools.reconciliation import ToolInvocationReconciliation

CREATED_AT = datetime(2026, 12, 25, tzinfo=UTC)
STARTED_AT = datetime(2026, 12, 25, 0, 1, tzinfo=UTC)
FINISHED_AT = datetime(2026, 12, 25, 0, 2, tzinfo=UTC)
RECOVERED_AT = datetime(2026, 12, 25, 0, 3, tzinfo=UTC)
INITIATED_BY = PrincipalId("principal-1")


class InMemoryToolInvocationSnapshotRepository:
    def __init__(self) -> None:
        self.items = {}

    def get(self, invocation_id):
        return self.items.get(invocation_id)

    def create(self, snapshot) -> None:
        if snapshot.invocation_id in self.items:
            raise ValueError("Snapshot already exists.")
        self.items[snapshot.invocation_id] = snapshot


class InMemoryToolApprovalRequestRepository:
    def __init__(self) -> None:
        self.items = {}

    def get(self, request_id):
        return self.items.get(request_id)

    def get_by_invocation(self, invocation_id):
        return next(
            (
                request
                for request in self.items.values()
                if request.invocation_id == invocation_id
            ),
            None,
        )

    def create(self, request) -> None:
        if self.get_by_invocation(request.invocation_id) is not None:
            raise ValueError("Approval request already exists.")
        self.items[request.id] = request

    def resolve(self, request) -> None:
        current = self.items.get(request.id)
        if current is None or current.status != ToolApprovalStatus.PENDING:
            raise ValueError("Approval request does not exist or is already resolved.")
        if request.status == ToolApprovalStatus.PENDING:
            raise ValueError("Approval request must be resolved.")
        self.items[request.id] = request


def prepare_pending_approval(application):
    service, executions, attempts, events, unit_of_work = application

    execution = service.create(
        ExecutionId("execution-1"),
        INITIATED_BY,
        make_request(),
        CREATED_AT,
    )
    service.attach_initial_attempt(
        execution.id,
        ExecutionAttemptId("attempt-1"),
        CREATED_AT,
    )
    service.start(execution.id, EventId("event-started"), STARTED_AT)

    invocation, reservation, snapshot, approval = make_approval_invocation()
    service.reserve_tool_invocation_for_approval(
        execution_id=execution.id,
        attempt_id=reservation.attempt_id,
        invocation=invocation,
        reservation=reservation,
        snapshot=snapshot,
        approval_request=approval,
        tool_call_event_id=EventId("event-tool-call"),
        approval_event_id=EventId("event-approval-requested"),
    )

    return service, reservation, approval, events, unit_of_work


def make_request(
    workspace_snapshot_id: str | None = None,
) -> ExecutionRequest:
    workspace_capture = (
        WorkspaceCapture(
            snapshot_id=workspace_snapshot_id,
        )
        if workspace_snapshot_id is not None
        else WorkspaceCapture(failure_reason="Workspace snapshot unavailable.")
    )

    return ExecutionRequest(
        agent_revision_id=AgentRevisionId("agent-revision-1"),
        task_revision_id=TaskRevisionId("task-revision-1"),
        runtime_id=RuntimeId("runtime-1"),
        runtime_revision_id="runtime-revision-1",
        model_config_snapshot_id=ModelConfigSnapshotId("model-config-1"),
        workspace_capture=workspace_capture,
        input={},
    )


class InMemoryExecutionRepository:
    def __init__(self) -> None:
        self.items = {}

    def get(self, execution_id):
        return self.items.get(execution_id)

    def save(self, execution) -> None:
        self.items[execution.id] = execution


class InMemoryAttemptRepository:
    def __init__(self) -> None:
        self.items = {}

    def list_by_execution(self, execution_id):
        return [
            attempt
            for attempt in self.items.values()
            if attempt.execution_id == execution_id
        ]

    def save(self, attempt) -> None:
        self.items[attempt.id] = attempt


class InMemoryEventRepository:
    def __init__(self) -> None:
        self.items = {}

    def list_by_execution(self, execution_id):
        return sorted(
            (
                event
                for event in self.items.values()
                if event.execution_id == execution_id
            ),
            key=lambda event: event.sequence,
        )

    def save(self, event) -> None:
        self.items[event.id] = event


class InMemoryToolInvocationReservationRepository:
    def __init__(self) -> None:
        self.items = {}

    def get(self, reservation_id):
        return self.items.get(reservation_id)

    def list_unresolved_by_attempt(self, execution_id, attempt_id):
        return [
            reservation
            for reservation in self.items.values()
            if reservation.execution_id == execution_id
            and reservation.attempt_id == attempt_id
            and reservation.status.value == "reserved"
        ]

    def create(self, reservation) -> None:
        self.items[reservation.id] = reservation

    def resolve(self, reservation_id, status) -> None:
        reservation = self.items[reservation_id]
        self.items[reservation_id] = reservation.model_copy(update={"status": status})


class InMemoryToolInvocationReconciliationRepository:
    """In-memory repository for tool invocation reconciliations."""

    def __init__(self) -> None:
        self.items: dict[
            ToolInvocationId,
            ToolInvocationReconciliation,
        ] = {}

    def get(
        self,
        reservation_id: ToolInvocationId,
    ) -> ToolInvocationReconciliation | None:
        """Retrieve a reconciliation by reservation identity."""
        return self.items.get(reservation_id)

    def create(
        self,
        reconciliation: ToolInvocationReconciliation,
    ) -> None:
        """Persist a reconciliation."""
        if reconciliation.reservation_id in self.items:
            raise ValueError("Reconciliation already exists.")
        self.items[reconciliation.reservation_id] = reconciliation


class InMemoryUnitOfWork:
    def __init__(
        self,
        executions: InMemoryExecutionRepository,
        attempts: InMemoryAttemptRepository,
        events: InMemoryEventRepository,
        reservations: InMemoryToolInvocationReservationRepository,
        reconciliations: InMemoryToolInvocationReconciliationRepository,
        snapshots: InMemoryToolInvocationSnapshotRepository,
        approvals: InMemoryToolApprovalRequestRepository,
    ) -> None:
        self.executions = executions
        self.attempts = attempts
        self.events = events
        self.reservations = reservations
        self.reconciliations = reconciliations
        self.snapshots = snapshots
        self.approvals = approvals
        self.commits = 0
        self.rollbacks = 0

    @contextmanager
    def __call__(self, *, write: bool = False) -> Iterator[None]:
        execution_snapshot = self.executions.items.copy()
        attempt_snapshot = self.attempts.items.copy()
        event_snapshot = self.events.items.copy()
        reservation_snapshot = self.reservations.items.copy()
        reconciliation_snapshot = self.reconciliations.items.copy()
        invocation_snapshot = self.snapshots.items.copy()
        approval_snapshot = self.approvals.items.copy()

        try:
            yield
        except Exception:
            self.executions.items = execution_snapshot
            self.attempts.items = attempt_snapshot
            self.events.items = event_snapshot
            self.reservations.items = reservation_snapshot
            self.reconciliations.items = reconciliation_snapshot
            self.snapshots.items = invocation_snapshot
            self.approvals.items = approval_snapshot
            self.rollbacks += 1
            raise
        else:
            self.commits += 1


@pytest.fixture
def application():
    executions = InMemoryExecutionRepository()
    attempts = InMemoryAttemptRepository()
    events = InMemoryEventRepository()
    reservations = InMemoryToolInvocationReservationRepository()
    reconciliations = InMemoryToolInvocationReconciliationRepository()
    snapshots = InMemoryToolInvocationSnapshotRepository()
    approvals = InMemoryToolApprovalRequestRepository()
    unit_of_work = InMemoryUnitOfWork(
        executions,
        attempts,
        events,
        reservations,
        reconciliations,
        snapshots,
        approvals,
    )

    service = ExecutionLifecycleApplicationService(
        execution_repository=executions,
        attempt_repository=attempts,
        tool_invocation_reservation_repository=reservations,
        tool_invocation_reconciliation_repository=reconciliations,
        tool_invocation_snapshot_repository=snapshots,
        tool_approval_request_repository=approvals,
        event_repository=events,
        unit_of_work=unit_of_work,
    )

    return service, executions, attempts, events, unit_of_work


def test_creates_and_persists_execution(application) -> None:
    service, executions, attempts, events, unit_of_work = application

    execution = service.create(
        execution_id=ExecutionId("execution-1"),
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )

    assert executions.get(execution.id) == execution
    assert attempts.list_by_execution(execution.id) == []
    assert events.list_by_execution(execution.id) == []
    assert execution.status == ExecutionStatus.PENDING
    assert unit_of_work.commits == 1


def test_attaches_and_persists_initial_attempt(application) -> None:
    service, executions, attempts, _, unit_of_work = application

    execution = service.create(
        execution_id=ExecutionId("execution-1"),
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )

    updated_execution, attempt = service.attach_initial_attempt(
        execution_id=execution.id,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )

    assert executions.get(execution.id) == updated_execution
    assert attempts.list_by_execution(execution.id) == [attempt]
    assert updated_execution.current_attempt_id == attempt.id
    assert unit_of_work.commits == 2


def test_starts_attempt_and_persists_started_event(application) -> None:
    service, executions, attempts, events, unit_of_work = application

    execution = service.create(
        execution_id=ExecutionId("execution-1"),
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )
    service.attach_initial_attempt(
        execution_id=execution.id,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )

    updated_execution, updated_attempt = service.start(
        execution_id=execution.id,
        event_id=EventId("event-started"),
        started_at=STARTED_AT,
    )

    history = events.list_by_execution(execution.id)

    assert executions.get(execution.id) == updated_execution
    assert attempts.list_by_execution(execution.id) == [updated_attempt]
    assert updated_execution.status == ExecutionStatus.RUNNING
    assert updated_attempt.status == AttemptStatus.RUNNING
    assert len(history) == 1
    assert history[0].event_type == ExecutionEventType.ATTEMPT_STARTED
    assert history[0].sequence == 1
    assert unit_of_work.commits == 3


def test_finishes_attempt_and_persists_terminal_event(application) -> None:
    service, executions, attempts, events, unit_of_work = application

    execution = service.create(
        execution_id=ExecutionId("execution-1"),
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )
    service.attach_initial_attempt(
        execution_id=execution.id,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )
    service.start(
        execution_id=execution.id,
        event_id=EventId("event-started"),
        started_at=STARTED_AT,
    )

    updated_execution, updated_attempt = service.finish(
        execution_id=execution.id,
        status=AttemptStatus.SUCCEEDED,
        event_id=EventId("event-finished"),
        finished_at=FINISHED_AT,
    )

    history = events.list_by_execution(execution.id)

    assert executions.get(execution.id) == updated_execution
    assert attempts.list_by_execution(execution.id) == [updated_attempt]
    assert updated_execution.status == ExecutionStatus.SUCCEEDED
    assert updated_attempt.status == AttemptStatus.SUCCEEDED
    assert [event.sequence for event in history] == [1, 2]
    assert history[-1].event_type == ExecutionEventType.ATTEMPT_SUCCEEDED
    assert unit_of_work.commits == 4


def test_rolls_back_all_persistence_when_event_save_fails(application) -> None:
    service, executions, attempts, events, unit_of_work = application

    execution = service.create(
        execution_id=ExecutionId("execution-1"),
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )
    service.attach_initial_attempt(
        execution_id=execution.id,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )

    def fail_save(event) -> None:
        raise RuntimeError("Event persistence failed.")

    events.save = fail_save

    with pytest.raises(RuntimeError, match="Event persistence failed"):
        service.start(
            execution_id=execution.id,
            event_id=EventId("event-started"),
            started_at=STARTED_AT,
        )

    persisted_execution = executions.get(execution.id)
    persisted_attempts = attempts.list_by_execution(execution.id)

    assert persisted_execution.status == ExecutionStatus.PENDING
    assert persisted_execution.current_attempt_id == ExecutionAttemptId("attempt-1")
    assert persisted_attempts[0].status == AttemptStatus.PENDING
    assert events.items == {}
    assert unit_of_work.rollbacks == 1


def test_rejects_initial_attempt_when_persisted_history_is_invalid(
    application,
) -> None:
    service, executions, attempts, _, unit_of_work = application

    execution = service.create(
        execution_id=ExecutionId("execution-1"),
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )

    orphaned_attempt = ExecutionAttemptService().create_initial(
        execution.id,
        ExecutionAttemptId("attempt-1"),
        CREATED_AT,
    )
    attempts.save(orphaned_attempt)

    with pytest.raises(ValueError):
        service.attach_initial_attempt(
            execution_id=execution.id,
            attempt_id=ExecutionAttemptId("attempt-2"),
            created_at=CREATED_AT,
        )

    assert executions.get(execution.id) == execution
    assert len(attempts.list_by_execution(execution.id)) == 1
    assert unit_of_work.rollbacks == 1


def test_recovers_interrupted_execution_and_persists_new_attempt(
    application,
) -> None:
    service, executions, attempts, events, unit_of_work = application

    execution = service.create(
        execution_id=ExecutionId("execution-1"),
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )
    service.attach_initial_attempt(
        execution_id=execution.id,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )
    service.start(
        execution_id=execution.id,
        event_id=EventId("event-started"),
        started_at=STARTED_AT,
    )
    service.finish(
        execution_id=execution.id,
        status=AttemptStatus.INTERRUPTED,
        event_id=EventId("event-interrupted"),
        finished_at=FINISHED_AT,
    )

    new_execution_id = ExecutionId("execution-recovered")
    original_execution = service.get_execution(execution.id)

    updated_execution, recovered_attempt = service.recover(
        execution_id=execution.id,
        interrupted_attempt_id=ExecutionAttemptId("attempt-1"),
        new_execution_id=new_execution_id,
        new_attempt_id=ExecutionAttemptId("attempt-2"),
        created_at=RECOVERED_AT,
    )

    original_history = attempts.list_by_execution(execution.id)
    original_events = events.list_by_execution(execution.id)
    recovered_history = attempts.list_by_execution(new_execution_id)

    assert executions.get(execution.id) == original_execution
    assert updated_execution.id == new_execution_id
    assert updated_execution.recovered_from_execution_id == execution.id
    assert executions.get(new_execution_id) == updated_execution
    assert updated_execution.status == ExecutionStatus.PENDING
    assert updated_execution.current_attempt_id == recovered_attempt.id
    assert recovered_attempt.execution_id == new_execution_id
    assert recovered_attempt.attempt_number == 1
    assert recovered_attempt.status == AttemptStatus.PENDING
    assert recovered_attempt.recovered_from_attempt_id is None
    assert len(original_history) == 1
    assert len(recovered_history) == 1
    assert [event.sequence for event in original_events] == [1, 2]
    assert original_events[-1].event_type == ExecutionEventType.ATTEMPT_INTERRUPTED
    assert unit_of_work.commits == 6


def test_records_runtime_activity_event(application) -> None:
    service, _, attempts, events, unit_of_work = application

    execution = service.create(
        ExecutionId("execution-1"),
        INITIATED_BY,
        make_request(),
        CREATED_AT,
    )
    service.attach_initial_attempt(
        execution.id,
        ExecutionAttemptId("attempt-1"),
        CREATED_AT,
    )
    service.start(execution.id, EventId("event-started"), STARTED_AT)

    runtime_event = RuntimeEvent(
        event_type=ExecutionEventType.OUTPUT,
        timestamp=FINISHED_AT,
        payload={"content": "Agent output"},
    )

    event = service.record_runtime_event(
        execution.id,
        ExecutionAttemptId("attempt-1"),
        EventId("event-output"),
        runtime_event,
    )

    history = events.list_by_execution(execution.id)

    assert event.sequence == 2
    assert event.event_type == ExecutionEventType.OUTPUT
    assert event.payload == runtime_event.payload
    assert event.timestamp == runtime_event.timestamp
    assert history[-1] == event
    assert attempts.list_by_execution(execution.id)[0].status == AttemptStatus.RUNNING
    assert unit_of_work.commits == 4


def test_rejects_runtime_event_from_non_current_attempt(application) -> None:
    service, _, _, events, unit_of_work = application

    execution = service.create(
        ExecutionId("execution-1"), INITIATED_BY, make_request(), CREATED_AT
    )
    service.attach_initial_attempt(
        execution.id, ExecutionAttemptId("attempt-1"), CREATED_AT
    )
    service.start(execution.id, EventId("event-started"), STARTED_AT)

    with pytest.raises(ValueError, match="current attempt"):
        service.record_runtime_event(
            execution.id,
            ExecutionAttemptId("attempt-other"),
            EventId("event-output"),
            RuntimeEvent(
                event_type=ExecutionEventType.OUTPUT,
                timestamp=FINISHED_AT,
                payload={},
            ),
        )

    assert len(events.list_by_execution(execution.id)) == 1
    assert unit_of_work.rollbacks == 1


@pytest.mark.parametrize(
    "event_type",
    [
        ExecutionEventType.ATTEMPT_STARTED,
        ExecutionEventType.ATTEMPT_SUCCEEDED,
        ExecutionEventType.ATTEMPT_FAILED,
        ExecutionEventType.ATTEMPT_CANCELLED,
        ExecutionEventType.ATTEMPT_INTERRUPTED,
    ],
)
def test_rejects_runtime_lifecycle_events(application, event_type) -> None:
    service, _, _, events, unit_of_work = application

    execution = service.create(
        ExecutionId("execution-1"), INITIATED_BY, make_request(), CREATED_AT
    )
    service.attach_initial_attempt(
        execution.id, ExecutionAttemptId("attempt-1"), CREATED_AT
    )
    service.start(execution.id, EventId("event-started"), STARTED_AT)

    with pytest.raises(ValueError, match="lifecycle event"):
        service.record_runtime_event(
            execution.id,
            ExecutionAttemptId("attempt-1"),
            EventId("event-runtime"),
            RuntimeEvent(
                event_type=event_type,
                timestamp=FINISHED_AT,
                payload={},
            ),
        )

    assert len(events.list_by_execution(execution.id)) == 1
    assert unit_of_work.rollbacks == 0


@pytest.mark.parametrize(
    "event_type",
    [
        ExecutionEventType.HUMAN_APPROVAL_REQUESTED,
        ExecutionEventType.HUMAN_APPROVAL_RESOLVED,
    ],
)
def test_rejects_runtime_approval_events(application, event_type) -> None:
    service, _, _, events, unit_of_work = application

    execution = service.create(
        ExecutionId("execution-1"), INITIATED_BY, make_request(), CREATED_AT
    )
    service.attach_initial_attempt(
        execution.id, ExecutionAttemptId("attempt-1"), CREATED_AT
    )
    service.start(execution.id, EventId("event-started"), STARTED_AT)

    with pytest.raises(ValueError, match="lifecycle event"):
        service.record_runtime_event(
            execution.id,
            ExecutionAttemptId("attempt-1"),
            EventId("event-runtime"),
            RuntimeEvent(
                event_type=event_type,
                timestamp=FINISHED_AT,
                payload={},
            ),
        )

    assert len(events.list_by_execution(execution.id)) == 1
    assert unit_of_work.rollbacks == 0


def test_preserves_terminal_payload(application) -> None:
    service, _, _, events, _ = application

    execution = service.create(
        ExecutionId("execution-1"), INITIATED_BY, make_request(), CREATED_AT
    )
    service.attach_initial_attempt(
        execution.id, ExecutionAttemptId("attempt-1"), CREATED_AT
    )
    service.start(execution.id, EventId("event-started"), STARTED_AT)

    payload = RuntimeEvent(
        event_type=ExecutionEventType.ATTEMPT_FAILED,
        timestamp=FINISHED_AT,
        payload={
            "code": "langgraph_execution_failed",
            "message": "LangGraph execution failed.",
            "retryable": False,
            "details": {"exception_type": "RuntimeError"},
        },
    ).payload

    service.finish(
        execution.id,
        AttemptStatus.FAILED,
        EventId("event-failed"),
        FINISHED_AT,
        payload=payload,
    )

    terminal = events.list_by_execution(execution.id)[-1]
    assert terminal.event_type == ExecutionEventType.ATTEMPT_FAILED
    assert terminal.payload == payload


def test_get_execution_returns_persisted_execution(application) -> None:
    service, executions, _, _, unit_of_work = application

    execution = service.create(
        execution_id=ExecutionId("execution-1"),
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )

    result = service.get_execution(execution.id)

    assert result == execution
    assert executions.get(execution.id) == execution
    assert unit_of_work.commits == 2


def test_recovery_and_start_roll_back_atomically_when_event_save_fails(
    application,
) -> None:
    service, executions, attempts, events, unit_of_work = application

    execution = service.create(
        ExecutionId("execution-1"),
        INITIATED_BY,
        make_request(),
        CREATED_AT,
    )
    service.attach_initial_attempt(
        execution.id,
        ExecutionAttemptId("attempt-1"),
        CREATED_AT,
    )
    service.start(
        execution.id,
        EventId("event-started"),
        STARTED_AT,
    )
    service.finish(
        execution.id,
        AttemptStatus.INTERRUPTED,
        EventId("event-interrupted"),
        FINISHED_AT,
    )

    def fail_on_started_event(event) -> None:
        if event.event_type == ExecutionEventType.ATTEMPT_STARTED:
            raise RuntimeError("Started event persistence failed.")
        events.items[event.id] = event

    events.save = fail_on_started_event

    with pytest.raises(RuntimeError, match="Started event persistence failed"):
        service.recover_and_start(
            execution.id,
            ExecutionAttemptId("attempt-1"),
            ExecutionId("execution-recovered"),
            ExecutionAttemptId("attempt-2"),
            EventId("event-recovered-started"),
            RECOVERED_AT,
            RECOVERED_AT,
        )

    persisted_execution = executions.get(execution.id)
    persisted_attempts = attempts.list_by_execution(execution.id)
    persisted_events = events.list_by_execution(execution.id)

    assert persisted_execution.status == ExecutionStatus.INTERRUPTED
    assert persisted_execution.current_attempt_id == ExecutionAttemptId("attempt-1")
    assert executions.get(ExecutionId("execution-recovered")) is None
    assert len(persisted_attempts) == 1
    assert persisted_attempts[0].status == AttemptStatus.INTERRUPTED
    assert [event.event_type for event in persisted_events] == [
        ExecutionEventType.ATTEMPT_STARTED,
        ExecutionEventType.ATTEMPT_INTERRUPTED,
    ]
    assert unit_of_work.rollbacks == 1


def prepare_interrupted_execution(application):
    service, executions, attempts, events, unit_of_work = application

    execution = service.create(
        ExecutionId("execution-1"),
        INITIATED_BY,
        make_request(),
        CREATED_AT,
    )
    service.attach_initial_attempt(
        execution.id,
        ExecutionAttemptId("attempt-1"),
        CREATED_AT,
    )
    service.start(
        execution.id,
        EventId("event-started"),
        STARTED_AT,
    )
    service.finish(
        execution.id,
        AttemptStatus.INTERRUPTED,
        EventId("event-interrupted"),
        FINISHED_AT,
    )

    return service, executions, attempts, events, unit_of_work


def make_approval_invocation():
    invocation = ToolInvocation(
        execution_id=ExecutionId("execution-1"),
        tool_id=ToolId("tool-1"),
        operation="write",
        arguments={"content": "sensitive"},
    )
    reservation = ToolInvocationReservation(
        id=ToolInvocationId("invocation-1"),
        execution_id=ExecutionId("execution-1"),
        attempt_id=ExecutionAttemptId("attempt-1"),
        correlation_id=CorrelationId("correlation-1"),
        status=ToolInvocationStatus.RESERVED,
    )
    snapshot = ToolInvocationSnapshot(
        invocation_id=reservation.id,
        execution_id=reservation.execution_id,
        attempt_id=reservation.attempt_id,
        storage_ref="sha256:encrypted-content",
        encryption_key_ref="env://ICM_SNAPSHOT_KEY",
        format_version=1,
        created_at=STARTED_AT,
    )
    approval = ToolApprovalRequest(
        id=ApprovalRequestId("approval-1"),
        invocation_id=reservation.id,
        execution_id=reservation.execution_id,
        attempt_id=reservation.attempt_id,
        tool_id=invocation.tool_id,
        operation=invocation.operation,
        requested_by_principal_id=INITIATED_BY,
        created_at=FINISHED_AT,
    )
    return invocation, reservation, snapshot, approval


def test_reserves_tool_invocation_for_approval_atomically(application) -> None:
    service, _, _, events, unit_of_work = application

    execution = service.create(
        ExecutionId("execution-1"),
        INITIATED_BY,
        make_request(),
        CREATED_AT,
    )
    service.attach_initial_attempt(
        execution.id,
        ExecutionAttemptId("attempt-1"),
        CREATED_AT,
    )
    service.start(execution.id, EventId("event-started"), STARTED_AT)

    invocation, reservation, snapshot, approval = make_approval_invocation()

    tool_call_event, approval_event = service.reserve_tool_invocation_for_approval(
        execution_id=execution.id,
        attempt_id=reservation.attempt_id,
        invocation=invocation,
        reservation=reservation,
        snapshot=snapshot,
        approval_request=approval,
        tool_call_event_id=EventId("event-tool-call"),
        approval_event_id=EventId("event-approval-requested"),
    )

    assert service._tool_invocation_reservations.get(reservation.id) == reservation
    assert service._tool_invocation_snapshots.get(reservation.id) == snapshot
    assert service._tool_approval_requests.get_by_invocation(reservation.id) == approval
    assert tool_call_event.event_type == ExecutionEventType.TOOL_CALL
    assert approval_event.event_type == ExecutionEventType.HUMAN_APPROVAL_REQUESTED

    history = events.list_by_execution(execution.id)
    assert [event.event_type for event in history] == [
        ExecutionEventType.ATTEMPT_STARTED,
        ExecutionEventType.TOOL_CALL,
        ExecutionEventType.HUMAN_APPROVAL_REQUESTED,
    ]
    assert all("sensitive" not in str(event.payload) for event in history)
    assert unit_of_work.commits == 4


def test_rolls_back_tool_invocation_when_approval_event_persistence_fails(
    application,
) -> None:
    service, _, _, events, unit_of_work = application

    execution = service.create(
        ExecutionId("execution-1"),
        INITIATED_BY,
        make_request(),
        CREATED_AT,
    )
    service.attach_initial_attempt(
        execution.id,
        ExecutionAttemptId("attempt-1"),
        CREATED_AT,
    )
    service.start(execution.id, EventId("event-started"), STARTED_AT)

    invocation, reservation, snapshot, approval = make_approval_invocation()
    original_events = events.list_by_execution(execution.id)
    original_save = events.save

    def fail_on_approval_event(event) -> None:
        if event.event_type == ExecutionEventType.HUMAN_APPROVAL_REQUESTED:
            raise RuntimeError("Approval event persistence failed.")
        original_save(event)

    events.save = fail_on_approval_event

    with pytest.raises(RuntimeError, match="Approval event persistence failed"):
        service.reserve_tool_invocation_for_approval(
            execution_id=execution.id,
            attempt_id=reservation.attempt_id,
            invocation=invocation,
            reservation=reservation,
            snapshot=snapshot,
            approval_request=approval,
            tool_call_event_id=EventId("event-tool-call"),
            approval_event_id=EventId("event-approval-requested"),
        )

    assert service._tool_invocation_reservations.get(reservation.id) is None
    assert service._tool_invocation_snapshots.get(reservation.id) is None
    assert service._tool_approval_requests.get_by_invocation(reservation.id) is None
    assert events.list_by_execution(execution.id) == original_events
    assert unit_of_work.rollbacks == 1


def test_rejects_approval_request_from_different_principal(application) -> None:
    service, _, _, events, unit_of_work = application

    execution = service.create(
        ExecutionId("execution-1"),
        INITIATED_BY,
        make_request(),
        CREATED_AT,
    )
    service.attach_initial_attempt(
        execution.id,
        ExecutionAttemptId("attempt-1"),
        CREATED_AT,
    )
    service.start(execution.id, EventId("event-started"), STARTED_AT)

    invocation, reservation, snapshot, approval = make_approval_invocation()
    approval = approval.model_copy(
        update={"requested_by_principal_id": PrincipalId("principal-other")}
    )

    with pytest.raises(ValueError, match="execution initiator"):
        service.reserve_tool_invocation_for_approval(
            execution_id=execution.id,
            attempt_id=reservation.attempt_id,
            invocation=invocation,
            reservation=reservation,
            snapshot=snapshot,
            approval_request=approval,
            tool_call_event_id=EventId("event-tool-call"),
            approval_event_id=EventId("event-approval-requested"),
        )

    assert service._tool_invocation_reservations.get(reservation.id) is None
    assert service._tool_invocation_snapshots.get(reservation.id) is None
    assert service._tool_approval_requests.get_by_invocation(reservation.id) is None
    assert len(events.list_by_execution(execution.id)) == 1
    assert unit_of_work.rollbacks == 1


def test_rejects_snapshot_with_mismatched_invocation_scope(application) -> None:
    service, _, _, events, unit_of_work = application

    execution = service.create(
        ExecutionId("execution-1"),
        INITIATED_BY,
        make_request(),
        CREATED_AT,
    )
    service.attach_initial_attempt(
        execution.id,
        ExecutionAttemptId("attempt-1"),
        CREATED_AT,
    )
    service.start(execution.id, EventId("event-started"), STARTED_AT)

    invocation, reservation, snapshot, approval = make_approval_invocation()
    snapshot = snapshot.model_copy(
        update={"execution_id": ExecutionId("execution-other")}
    )

    with pytest.raises(ValueError, match="snapshot"):
        service.reserve_tool_invocation_for_approval(
            execution_id=execution.id,
            attempt_id=reservation.attempt_id,
            invocation=invocation,
            reservation=reservation,
            snapshot=snapshot,
            approval_request=approval,
            tool_call_event_id=EventId("event-tool-call"),
            approval_event_id=EventId("event-approval-requested"),
        )

    assert service._tool_invocation_reservations.get(reservation.id) is None
    assert service._tool_invocation_snapshots.get(reservation.id) is None
    assert service._tool_approval_requests.get_by_invocation(reservation.id) is None
    assert len(events.list_by_execution(execution.id)) == 1
    assert unit_of_work.rollbacks == 0


def test_rejects_duplicate_invocation_snapshot(application) -> None:
    service, _, _, events, unit_of_work = application

    execution = service.create(
        ExecutionId("execution-1"),
        INITIATED_BY,
        make_request(),
        CREATED_AT,
    )
    service.attach_initial_attempt(
        execution.id,
        ExecutionAttemptId("attempt-1"),
        CREATED_AT,
    )
    service.start(execution.id, EventId("event-started"), STARTED_AT)

    invocation, reservation, snapshot, approval = make_approval_invocation()
    service._tool_invocation_snapshots.create(snapshot)
    original_events = events.list_by_execution(execution.id)

    with pytest.raises(ValueError, match="snapshot already exists"):
        service.reserve_tool_invocation_for_approval(
            execution_id=execution.id,
            attempt_id=reservation.attempt_id,
            invocation=invocation,
            reservation=reservation,
            snapshot=snapshot,
            approval_request=approval,
            tool_call_event_id=EventId("event-tool-call"),
            approval_event_id=EventId("event-approval-requested"),
        )

    assert service._tool_invocation_reservations.get(reservation.id) is None
    assert service._tool_invocation_snapshots.get(reservation.id) == snapshot
    assert service._tool_approval_requests.get_by_invocation(reservation.id) is None
    assert events.list_by_execution(execution.id) == original_events
    assert unit_of_work.rollbacks == 1


def test_rejects_duplicate_approval_request(application) -> None:
    service, _, _, events, unit_of_work = application

    execution = service.create(
        ExecutionId("execution-1"),
        INITIATED_BY,
        make_request(),
        CREATED_AT,
    )
    service.attach_initial_attempt(
        execution.id,
        ExecutionAttemptId("attempt-1"),
        CREATED_AT,
    )
    service.start(execution.id, EventId("event-started"), STARTED_AT)

    invocation, reservation, snapshot, approval = make_approval_invocation()
    service._tool_approval_requests.create(approval)
    original_events = events.list_by_execution(execution.id)

    with pytest.raises(ValueError, match="Approval request already exists"):
        service.reserve_tool_invocation_for_approval(
            execution_id=execution.id,
            attempt_id=reservation.attempt_id,
            invocation=invocation,
            reservation=reservation,
            snapshot=snapshot,
            approval_request=approval,
            tool_call_event_id=EventId("event-tool-call"),
            approval_event_id=EventId("event-approval-requested"),
        )

    assert service._tool_invocation_reservations.get(reservation.id) is None
    assert service._tool_invocation_snapshots.get(reservation.id) is None
    assert service._tool_approval_requests.get_by_invocation(reservation.id) == approval
    assert events.list_by_execution(execution.id) == original_events
    assert unit_of_work.rollbacks == 1


@pytest.mark.parametrize(
    "decision",
    [ToolApprovalStatus.APPROVED, ToolApprovalStatus.REJECTED],
)
def test_resolves_tool_approval_without_resolving_invocation(
    application,
    decision: ToolApprovalStatus,
) -> None:
    service, reservation, approval, events, unit_of_work = prepare_pending_approval(
        application
    )

    with unit_of_work(write=True):
        event = service._resolve_tool_approval_in_transaction(
            request_id=approval.id,
            decision=decision,
            resolver_principal_id=PrincipalId("principal-approver"),
            resolved_at=RECOVERED_AT,
            event_id=EventId("event-approval-resolved"),
        )

    resolved = service._tool_approval_requests.get_by_invocation(reservation.id)

    assert event.event_type == ExecutionEventType.HUMAN_APPROVAL_RESOLVED
    assert resolved.status == decision
    assert resolved.resolved_by_principal_id == PrincipalId("principal-approver")
    assert service._tool_invocation_reservations.get(reservation.id).status == (
        ToolInvocationStatus.RESERVED
    )
    assert events.list_by_execution(reservation.execution_id)[-1] == event
    assert event.correlation_id == reservation.correlation_id
    assert unit_of_work.commits == 5


def test_rolls_back_approval_resolution_when_event_persistence_fails(
    application,
) -> None:
    service, reservation, approval, events, unit_of_work = prepare_pending_approval(
        application
    )
    original_events = events.list_by_execution(reservation.execution_id)
    original_save = events.save

    def fail_on_resolution(event) -> None:
        if event.event_type == ExecutionEventType.HUMAN_APPROVAL_RESOLVED:
            raise RuntimeError("Simulated event persistence failure.")
        original_save(event)

    events.save = fail_on_resolution

    with pytest.raises(RuntimeError, match="event persistence failure"):
        with unit_of_work(write=True):
            service._resolve_tool_approval_in_transaction(
                request_id=approval.id,
                decision=ToolApprovalStatus.APPROVED,
                resolver_principal_id=PrincipalId("principal-approver"),
                resolved_at=RECOVERED_AT,
                event_id=EventId("event-approval-resolved"),
            )

    assert service._tool_approval_requests.get_by_invocation(reservation.id) == (
        approval
    )
    assert service._tool_invocation_reservations.get(reservation.id).status == (
        ToolInvocationStatus.RESERVED
    )
    assert events.list_by_execution(reservation.execution_id) == original_events
    assert unit_of_work.rollbacks == 1


def test_rejects_approval_with_mismatched_persisted_invocation_scope(
    application,
) -> None:
    service, reservation, approval, events, unit_of_work = prepare_pending_approval(
        application
    )
    mismatched = approval.model_copy(
        update={"execution_id": ExecutionId("execution-other")}
    )
    service._tool_approval_requests.items[approval.id] = mismatched
    original_events = events.list_by_execution(reservation.execution_id)

    with pytest.raises(ValueError, match="reservation"):
        with unit_of_work(write=True):
            service._resolve_tool_approval_in_transaction(
                request_id=approval.id,
                decision=ToolApprovalStatus.APPROVED,
                resolver_principal_id=PrincipalId("principal-approver"),
                resolved_at=RECOVERED_AT,
                event_id=EventId("event-approval-resolved"),
            )

    assert events.list_by_execution(reservation.execution_id) == original_events
    assert unit_of_work.rollbacks == 1


def test_rejects_already_resolved_approval(application) -> None:
    service, reservation, approval, events, unit_of_work = prepare_pending_approval(
        application
    )

    with unit_of_work(write=True):
        service._resolve_tool_approval_in_transaction(
            request_id=approval.id,
            decision=ToolApprovalStatus.APPROVED,
            resolver_principal_id=PrincipalId("principal-approver"),
            resolved_at=RECOVERED_AT,
            event_id=EventId("event-approval-resolved"),
        )

    original_events = events.list_by_execution(reservation.execution_id)

    with pytest.raises(ValueError, match="already resolved"):
        with unit_of_work(write=True):
            service._resolve_tool_approval_in_transaction(
                request_id=approval.id,
                decision=ToolApprovalStatus.REJECTED,
                resolver_principal_id=PrincipalId("principal-approver"),
                resolved_at=RECOVERED_AT,
                event_id=EventId("event-approval-resolved-again"),
            )

    assert events.list_by_execution(reservation.execution_id) == original_events
    assert unit_of_work.rollbacks == 1


def add_unresolved_reservation(service):
    reservation = ToolInvocationReservation(
        id=ToolInvocationId("invocation-1"),
        execution_id=ExecutionId("execution-1"),
        attempt_id=ExecutionAttemptId("attempt-1"),
        correlation_id=CorrelationId("correlation-1"),
        status=ToolInvocationStatus.RESERVED,
    )
    service._tool_invocation_reservations.create(reservation)
    return reservation


@pytest.mark.parametrize(
    "status",
    [ToolInvocationStatus.SUCCEEDED, ToolInvocationStatus.FAILED],
)
def test_reconciles_interrupted_tool_invocation(application, status) -> None:
    service, _, _, events, unit_of_work = prepare_interrupted_execution(application)
    reservation = add_unresolved_reservation(service)
    original_events = events.list_by_execution(reservation.execution_id)

    reconciliation = service.reconcile_tool_invocation(
        reservation.id,
        status,
        RECOVERED_AT,
    )

    assert reconciliation.reservation_id == reservation.id
    assert reconciliation.status == status
    assert service._tool_invocation_reconciliations.get(reservation.id) == (
        reconciliation
    )
    assert service._tool_invocation_reservations.get(reservation.id).status == status
    assert events.list_by_execution(reservation.execution_id) == original_events
    assert unit_of_work.commits == 5


def test_rejects_reconciliation_for_running_execution(application) -> None:
    service, _, _, _, unit_of_work = application

    execution = service.create(
        ExecutionId("execution-1"),
        INITIATED_BY,
        make_request(),
        CREATED_AT,
    )
    service.attach_initial_attempt(
        execution.id,
        ExecutionAttemptId("attempt-1"),
        CREATED_AT,
    )
    service.start(execution.id, EventId("event-started"), STARTED_AT)

    reservation = add_unresolved_reservation(service)

    with pytest.raises(ValueError, match="interrupted executions"):
        service.reconcile_tool_invocation(
            reservation.id,
            ToolInvocationStatus.SUCCEEDED,
            FINISHED_AT,
        )

    assert service._tool_invocation_reservations.get(reservation.id).status == (
        ToolInvocationStatus.RESERVED
    )
    assert unit_of_work.rollbacks == 1


def test_rejects_unknown_tool_invocation_reservation(application) -> None:
    service, _, _, _, unit_of_work = prepare_interrupted_execution(application)

    with pytest.raises(ValueError, match="not found"):
        service.reconcile_tool_invocation(
            ToolInvocationId("missing-invocation"),
            ToolInvocationStatus.SUCCEEDED,
            RECOVERED_AT,
        )

    assert unit_of_work.rollbacks == 1


def test_rejects_already_resolved_reservation(application) -> None:
    service, _, _, _, unit_of_work = prepare_interrupted_execution(application)
    reservation = add_unresolved_reservation(service)

    service._tool_invocation_reservations.resolve(
        reservation.id,
        ToolInvocationStatus.SUCCEEDED,
    )

    with pytest.raises(ValueError, match="already resolved"):
        service.reconcile_tool_invocation(
            reservation.id,
            ToolInvocationStatus.FAILED,
            RECOVERED_AT,
        )

    assert unit_of_work.rollbacks == 1


def test_rejects_reserved_reconciliation_status(application) -> None:
    service, _, _, _, unit_of_work = prepare_interrupted_execution(application)
    reservation = add_unresolved_reservation(service)

    with pytest.raises(ValueError, match="terminal status"):
        service.reconcile_tool_invocation(
            reservation.id,
            ToolInvocationStatus.RESERVED,
            RECOVERED_AT,
        )

    assert unit_of_work.rollbacks == 0


def test_rolls_back_reservation_when_reconciliation_persistence_fails(
    application,
) -> None:
    service, _, _, _, unit_of_work = prepare_interrupted_execution(application)
    reservation = add_unresolved_reservation(service)

    def fail_create(reconciliation) -> None:
        raise RuntimeError("Reconciliation persistence failed.")

    service._tool_invocation_reconciliations.create = fail_create

    with pytest.raises(RuntimeError, match="Reconciliation persistence failed"):
        service.reconcile_tool_invocation(
            reservation.id,
            ToolInvocationStatus.SUCCEEDED,
            RECOVERED_AT,
        )

    assert service._tool_invocation_reservations.get(reservation.id).status == (
        ToolInvocationStatus.RESERVED
    )
    assert service._tool_invocation_reconciliations.items == {}
    assert unit_of_work.rollbacks == 1


def test_recover_rejects_existing_new_execution_id(application) -> None:
    service, executions, attempts, events, _ = application

    original = service.create(
        execution_id=ExecutionId("execution-original"),
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )
    service.attach_initial_attempt(
        execution_id=original.id,
        attempt_id=ExecutionAttemptId("attempt-original"),
        created_at=CREATED_AT,
    )
    service.start(
        execution_id=original.id,
        event_id=EventId("event-original-started"),
        started_at=STARTED_AT,
    )
    service.finish(
        execution_id=original.id,
        status=AttemptStatus.INTERRUPTED,
        event_id=EventId("event-original-interrupted"),
        finished_at=FINISHED_AT,
    )

    existing = service.create(
        execution_id=ExecutionId("execution-existing"),
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )

    original_attempts = attempts.list_by_execution(original.id)
    original_events = events.list_by_execution(original.id)

    with pytest.raises(ValueError, match="already exists"):
        service.recover(
            execution_id=original.id,
            interrupted_attempt_id=ExecutionAttemptId("attempt-original"),
            new_execution_id=existing.id,
            new_attempt_id=ExecutionAttemptId("attempt-recovered"),
            created_at=RECOVERED_AT,
        )

    assert executions.get(existing.id) == existing
    assert executions.get(original.id).status == ExecutionStatus.INTERRUPTED
    assert attempts.list_by_execution(original.id) == original_attempts
    assert events.list_by_execution(original.id) == original_events
    assert attempts.list_by_execution(existing.id) == []


def test_recover_and_start_rejects_existing_new_execution_id(
    application,
) -> None:
    service, executions, attempts, events, _ = application

    original = service.create(
        execution_id=ExecutionId("execution-original"),
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )
    service.attach_initial_attempt(
        execution_id=original.id,
        attempt_id=ExecutionAttemptId("attempt-original"),
        created_at=CREATED_AT,
    )
    service.start(
        execution_id=original.id,
        event_id=EventId("event-original-started"),
        started_at=STARTED_AT,
    )
    service.finish(
        execution_id=original.id,
        status=AttemptStatus.INTERRUPTED,
        event_id=EventId("event-original-interrupted"),
        finished_at=FINISHED_AT,
    )

    existing = service.create(
        execution_id=ExecutionId("execution-existing"),
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )

    original_attempts = attempts.list_by_execution(original.id)
    original_events = events.list_by_execution(original.id)

    with pytest.raises(ValueError, match="already exists"):
        service.recover_and_start(
            execution_id=original.id,
            interrupted_attempt_id=ExecutionAttemptId("attempt-original"),
            new_execution_id=existing.id,
            new_attempt_id=ExecutionAttemptId("attempt-recovered"),
            started_event_id=EventId("event-recovered-started"),
            created_at=RECOVERED_AT,
            started_at=RECOVERED_AT,
        )

    assert executions.get(existing.id) == existing
    assert executions.get(original.id).status == ExecutionStatus.INTERRUPTED
    assert attempts.list_by_execution(original.id) == original_attempts
    assert events.list_by_execution(original.id) == original_events
    assert attempts.list_by_execution(existing.id) == []
    assert events.list_by_execution(existing.id) == []
