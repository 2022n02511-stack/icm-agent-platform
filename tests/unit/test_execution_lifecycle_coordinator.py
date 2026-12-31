"""Tests for the execution lifecycle coordinator."""

from datetime import UTC, datetime

import pytest

from icm_platform.domain.execution_services.lifecycle_coordinator import (
    ExecutionLifecycleCoordinator,
)
from icm_platform.domain.executions.models import (
    AttemptStatus,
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
    TaskRevisionId,
)

CREATED_AT = datetime(2026, 12, 25, tzinfo=UTC)
STARTED_AT = datetime(2026, 12, 25, 0, 1, tzinfo=UTC)
FINISHED_AT = datetime(2026, 12, 25, 0, 2, tzinfo=UTC)
RECOVERED_AT = datetime(2026, 12, 25, 0, 3, tzinfo=UTC)
INITIATED_BY = PrincipalId("principal-1")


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


@pytest.fixture
def coordinator() -> ExecutionLifecycleCoordinator:
    return ExecutionLifecycleCoordinator()


@pytest.fixture
def execution(coordinator: ExecutionLifecycleCoordinator):
    return coordinator.create(
        execution_id=ExecutionId("execution-1"),
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )


def test_creates_pending_execution(
    coordinator: ExecutionLifecycleCoordinator,
) -> None:
    execution = coordinator.create(
        execution_id=ExecutionId("execution-1"),
        initiated_by_principal_id=INITIATED_BY,
        request=make_request(),
        created_at=CREATED_AT,
    )

    assert execution.status == ExecutionStatus.PENDING
    assert execution.current_attempt_id is None
    coordinator.validate(execution, [])


def test_attaches_initial_attempt(
    coordinator: ExecutionLifecycleCoordinator,
    execution,
) -> None:
    updated_execution, attempt = coordinator.attach_initial_attempt(
        execution,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )

    assert updated_execution.current_attempt_id == attempt.id
    assert updated_execution.status == ExecutionStatus.PENDING
    assert attempt.attempt_number == 1
    assert attempt.status == AttemptStatus.PENDING

    coordinator.validate(updated_execution, [attempt])


def test_starts_execution_and_current_attempt(
    coordinator: ExecutionLifecycleCoordinator,
    execution,
) -> None:
    execution, attempt = coordinator.attach_initial_attempt(
        execution,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )

    updated_execution, updated_attempt = coordinator.start(
        execution,
        [attempt],
        started_at=STARTED_AT,
    )

    assert updated_execution.status == ExecutionStatus.RUNNING
    assert updated_execution.current_attempt_id == updated_attempt.id
    assert updated_attempt.status == AttemptStatus.RUNNING
    assert updated_attempt.started_at == STARTED_AT

    coordinator.validate(updated_execution, [updated_attempt])


def test_finishes_execution_and_current_attempt(
    coordinator: ExecutionLifecycleCoordinator,
    execution,
) -> None:
    execution, attempt = coordinator.attach_initial_attempt(
        execution,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )
    execution, attempt = coordinator.start(
        execution,
        [attempt],
        started_at=STARTED_AT,
    )

    updated_execution, updated_attempt = coordinator.finish(
        execution,
        [attempt],
        status=AttemptStatus.SUCCEEDED,
        finished_at=FINISHED_AT,
    )

    assert updated_execution.status == ExecutionStatus.SUCCEEDED
    assert updated_attempt.status == AttemptStatus.SUCCEEDED
    assert updated_attempt.finished_at == FINISHED_AT

    coordinator.validate(updated_execution, [updated_attempt])


def test_rejects_finishing_pending_execution(
    coordinator: ExecutionLifecycleCoordinator,
    execution,
) -> None:
    execution, attempt = coordinator.attach_initial_attempt(
        execution,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )

    with pytest.raises(ValueError):
        coordinator.finish(
            execution,
            [attempt],
            status=AttemptStatus.SUCCEEDED,
            finished_at=FINISHED_AT,
        )


def test_rejects_starting_with_invalid_history(
    coordinator: ExecutionLifecycleCoordinator,
    execution,
) -> None:
    execution, attempt = coordinator.attach_initial_attempt(
        execution,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )

    with pytest.raises(ValueError):
        coordinator.start(
            execution,
            [],
            started_at=STARTED_AT,
        )


def test_recovers_interrupted_execution(
    coordinator: ExecutionLifecycleCoordinator,
    execution,
) -> None:
    execution, first_attempt = coordinator.attach_initial_attempt(
        execution,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )
    execution, running_attempt = coordinator.start(
        execution,
        [first_attempt],
        started_at=STARTED_AT,
    )
    execution, interrupted_attempt = coordinator.finish(
        execution,
        [running_attempt],
        status=AttemptStatus.INTERRUPTED,
        finished_at=FINISHED_AT,
    )

    updated_execution, recovered_attempt = coordinator.recover(
        execution,
        [interrupted_attempt],
        interrupted_attempt_id=interrupted_attempt.id,
        new_execution_id=ExecutionId("execution-2"),
        new_attempt_id=ExecutionAttemptId("attempt-2"),
        created_at=RECOVERED_AT,
    )

    assert updated_execution.status == ExecutionStatus.PENDING
    assert updated_execution.current_attempt_id == recovered_attempt.id
    assert recovered_attempt.status == AttemptStatus.PENDING
    assert recovered_attempt.attempt_number == 1
    assert recovered_attempt.execution_id == updated_execution.id
    assert updated_execution.recovered_from_execution_id == execution.id
    assert execution.status == ExecutionStatus.INTERRUPTED

    coordinator.validate(
        updated_execution,
        [recovered_attempt],
    )


def test_rejects_recovery_of_non_interrupted_execution(
    coordinator: ExecutionLifecycleCoordinator,
    execution,
) -> None:
    execution, attempt = coordinator.attach_initial_attempt(
        execution,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )

    with pytest.raises(ValueError):
        coordinator.recover(
            execution,
            [attempt],
            interrupted_attempt_id=attempt.id,
            new_execution_id=ExecutionId("execution-2"),
            new_attempt_id=ExecutionAttemptId("attempt-2"),
            created_at=RECOVERED_AT,
        )


def test_preserves_original_execution_identity(
    coordinator: ExecutionLifecycleCoordinator,
    execution,
) -> None:
    updated_execution, attempt = coordinator.attach_initial_attempt(
        execution,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )

    assert updated_execution.id == execution.id
    assert updated_execution.request == execution.request
    assert updated_execution.created_at == execution.created_at
    assert execution.current_attempt_id is None
    assert attempt.execution_id == execution.id


def test_rejects_attaching_second_initial_attempt(
    coordinator: ExecutionLifecycleCoordinator,
    execution,
) -> None:
    execution, _ = coordinator.attach_initial_attempt(
        execution,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )

    with pytest.raises(ValueError):
        coordinator.attach_initial_attempt(
            execution,
            attempt_id=ExecutionAttemptId("attempt-2"),
            created_at=RECOVERED_AT,
        )


def test_rejects_non_terminal_finish_status(
    coordinator: ExecutionLifecycleCoordinator,
    execution,
) -> None:
    execution, attempt = coordinator.attach_initial_attempt(
        execution,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )
    execution, attempt = coordinator.start(
        execution,
        [attempt],
        started_at=STARTED_AT,
    )

    with pytest.raises(ValueError):
        coordinator.finish(
            execution,
            [attempt],
            status=AttemptStatus.PENDING,
            finished_at=FINISHED_AT,
        )


def test_failed_operation_preserves_original_models(
    coordinator: ExecutionLifecycleCoordinator,
    execution,
) -> None:
    execution, attempt = coordinator.attach_initial_attempt(
        execution,
        attempt_id=ExecutionAttemptId("attempt-1"),
        created_at=CREATED_AT,
    )
    original_execution = execution
    original_attempt = attempt

    with pytest.raises(ValueError):
        coordinator.finish(
            execution,
            [attempt],
            status=AttemptStatus.SUCCEEDED,
            finished_at=FINISHED_AT,
        )

    assert execution is original_execution
    assert attempt is original_attempt
    assert execution.status == ExecutionStatus.PENDING
    assert attempt.status == AttemptStatus.PENDING
