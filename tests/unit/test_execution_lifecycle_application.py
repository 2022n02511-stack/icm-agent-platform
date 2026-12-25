"""Tests for the execution lifecycle application service."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest

from icm_platform.application.execution_lifecycle import (
    ExecutionLifecycleApplicationService,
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
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    ModelConfigSnapshotId,
    RuntimeId,
    TaskRevisionId,
)

CREATED_AT = datetime(2026, 12, 25, tzinfo=UTC)
STARTED_AT = datetime(2026, 12, 25, 0, 1, tzinfo=UTC)
FINISHED_AT = datetime(2026, 12, 25, 0, 2, tzinfo=UTC)
RECOVERED_AT = datetime(2026, 12, 25, 0, 3, tzinfo=UTC)


def make_request() -> ExecutionRequest:
    return ExecutionRequest(
        agent_revision_id=AgentRevisionId("agent-revision-1"),
        task_revision_id=TaskRevisionId("task-revision-1"),
        runtime_id=RuntimeId("runtime-1"),
        runtime_revision_id="runtime-revision-1",
        model_config_snapshot_id=ModelConfigSnapshotId("model-config-1"),
        workspace_capture=WorkspaceCapture(
            failure_reason="Workspace snapshot unavailable."
        ),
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


class InMemoryUnitOfWork:
    def __init__(
        self,
        executions: InMemoryExecutionRepository,
        attempts: InMemoryAttemptRepository,
        events: InMemoryEventRepository,
    ) -> None:
        self.executions = executions
        self.attempts = attempts
        self.events = events
        self.commits = 0
        self.rollbacks = 0

    @contextmanager
    def __call__(self) -> Iterator[None]:
        execution_snapshot = self.executions.items.copy()
        attempt_snapshot = self.attempts.items.copy()
        event_snapshot = self.events.items.copy()

        try:
            yield
        except Exception:
            self.executions.items = execution_snapshot
            self.attempts.items = attempt_snapshot
            self.events.items = event_snapshot
            self.rollbacks += 1
            raise
        else:
            self.commits += 1


@pytest.fixture
def application():
    executions = InMemoryExecutionRepository()
    attempts = InMemoryAttemptRepository()
    events = InMemoryEventRepository()
    unit_of_work = InMemoryUnitOfWork(executions, attempts, events)

    service = ExecutionLifecycleApplicationService(
        execution_repository=executions,
        attempt_repository=attempts,
        event_repository=events,
        unit_of_work=unit_of_work,
    )

    return service, executions, attempts, events, unit_of_work


def test_creates_and_persists_execution(application) -> None:
    service, executions, attempts, events, unit_of_work = application

    execution = service.create(
        execution_id=ExecutionId("execution-1"),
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

    updated_execution, recovered_attempt = service.recover(
        execution_id=execution.id,
        interrupted_attempt_id=ExecutionAttemptId("attempt-1"),
        new_attempt_id=ExecutionAttemptId("attempt-2"),
        created_at=RECOVERED_AT,
    )

    history = attempts.list_by_execution(execution.id)
    event_history = events.list_by_execution(execution.id)

    assert executions.get(execution.id) == updated_execution
    assert updated_execution.status == ExecutionStatus.PENDING
    assert updated_execution.current_attempt_id == recovered_attempt.id
    assert recovered_attempt.attempt_number == 2
    assert recovered_attempt.status == AttemptStatus.PENDING
    assert recovered_attempt.recovered_from_attempt_id == ExecutionAttemptId(
        "attempt-1"
    )
    assert len(history) == 2
    assert [event.sequence for event in event_history] == [1, 2]
    assert event_history[-1].event_type == ExecutionEventType.ATTEMPT_INTERRUPTED
    assert unit_of_work.commits == 5
