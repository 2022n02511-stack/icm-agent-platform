"""Tests for execution lifecycle history validation."""

from datetime import UTC, datetime, timedelta

import pytest

from icm_platform.domain.execution_services.lifecycle_validation import (
    ExecutionLifecycleValidator,
)
from icm_platform.domain.executions import (
    AttemptStatus,
    Execution,
    ExecutionAttempt,
    ExecutionRequest,
    ExecutionStatus,
)
from icm_platform.domain.primitives import PrincipalId

CREATED_AT = datetime(2026, 12, 25, tzinfo=UTC)


def make_request() -> ExecutionRequest:
    return ExecutionRequest(
        agent_revision_id="agent-revision-1",
        task_revision_id="task-revision-1",
        runtime_id="langgraph",
        runtime_revision_id="runtime-revision-1",
        model_config_snapshot_id="model-config-1",
        workspace_capture={"snapshot_id": "snapshot-1"},
        input={"topic": "agent platforms"},
    )


def make_execution(**overrides: object) -> Execution:
    values: dict[str, object] = {
        "id": "execution-1",
        "initiated_by_principal_id": PrincipalId("principal-1"),
        "request": make_request(),
        "created_at": CREATED_AT,
    }
    values.update(overrides)
    return Execution.model_validate(values)


def make_attempt(**overrides: object) -> ExecutionAttempt:
    values: dict[str, object] = {
        "id": "attempt-1",
        "execution_id": "execution-1",
        "attempt_number": 1,
        "status": AttemptStatus.PENDING,
        "created_at": CREATED_AT,
    }
    values.update(overrides)
    return ExecutionAttempt.model_validate(values)


@pytest.fixture
def validator() -> ExecutionLifecycleValidator:
    return ExecutionLifecycleValidator()


def test_accepts_pending_execution_without_attempts(
    validator: ExecutionLifecycleValidator,
) -> None:
    execution = make_execution()

    validator.validate(execution, [])


def test_accepts_pending_execution_with_initial_attempt(
    validator: ExecutionLifecycleValidator,
) -> None:
    attempt = make_attempt()
    execution = make_execution(current_attempt_id=attempt.id)

    validator.validate(execution, [attempt])


def test_accepts_running_execution(
    validator: ExecutionLifecycleValidator,
) -> None:
    attempt = make_attempt(
        status=AttemptStatus.RUNNING,
        started_at=CREATED_AT + timedelta(seconds=1),
    )
    execution = make_execution(
        status=ExecutionStatus.RUNNING,
        current_attempt_id=attempt.id,
    )

    validator.validate(execution, [attempt])


@pytest.mark.parametrize(
    ("attempt_status", "execution_status"),
    [
        (AttemptStatus.SUCCEEDED, ExecutionStatus.SUCCEEDED),
        (AttemptStatus.FAILED, ExecutionStatus.FAILED),
        (AttemptStatus.CANCELLED, ExecutionStatus.CANCELLED),
        (AttemptStatus.INTERRUPTED, ExecutionStatus.INTERRUPTED),
    ],
)
def test_accepts_matching_terminal_states(
    validator: ExecutionLifecycleValidator,
    attempt_status: AttemptStatus,
    execution_status: ExecutionStatus,
) -> None:
    attempt = make_attempt(
        status=attempt_status,
        started_at=CREATED_AT + timedelta(seconds=1),
        finished_at=CREATED_AT + timedelta(seconds=2),
    )
    execution = make_execution(
        status=execution_status,
        current_attempt_id=attempt.id,
    )

    validator.validate(execution, [attempt])


def test_accepts_valid_recovery_history(
    validator: ExecutionLifecycleValidator,
) -> None:
    first = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=CREATED_AT + timedelta(seconds=1),
        finished_at=CREATED_AT + timedelta(seconds=2),
    )
    second = make_attempt(
        id="attempt-2",
        attempt_number=2,
        status=AttemptStatus.PENDING,
        created_at=CREATED_AT + timedelta(seconds=3),
        recovered_from_attempt_id=first.id,
    )
    execution = make_execution(current_attempt_id=second.id)

    validator.validate(execution, [first, second])


def test_accepts_multiple_recoveries(
    validator: ExecutionLifecycleValidator,
) -> None:
    first = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=CREATED_AT + timedelta(seconds=1),
        finished_at=CREATED_AT + timedelta(seconds=2),
    )
    second = make_attempt(
        id="attempt-2",
        attempt_number=2,
        status=AttemptStatus.INTERRUPTED,
        created_at=CREATED_AT + timedelta(seconds=3),
        started_at=CREATED_AT + timedelta(seconds=4),
        finished_at=CREATED_AT + timedelta(seconds=5),
        recovered_from_attempt_id=first.id,
    )
    third = make_attempt(
        id="attempt-3",
        attempt_number=3,
        status=AttemptStatus.PENDING,
        created_at=CREATED_AT + timedelta(seconds=6),
        recovered_from_attempt_id=second.id,
    )
    execution = make_execution(current_attempt_id=third.id)

    validator.validate(execution, [first, second, third])


def test_rejects_attempts_for_another_execution(
    validator: ExecutionLifecycleValidator,
) -> None:
    execution = make_execution()
    attempt = make_attempt(execution_id="execution-2")

    with pytest.raises(ValueError, match="same execution"):
        validator.validate(execution, [attempt])


def test_rejects_duplicate_attempt_ids(
    validator: ExecutionLifecycleValidator,
) -> None:
    first = make_attempt()
    second = make_attempt(
        attempt_number=2,
        status=AttemptStatus.INTERRUPTED,
        started_at=CREATED_AT + timedelta(seconds=1),
        finished_at=CREATED_AT + timedelta(seconds=2),
        recovered_from_attempt_id=first.id,
    )
    execution = make_execution(
        status=ExecutionStatus.INTERRUPTED,
        current_attempt_id=second.id,
    )

    with pytest.raises(ValueError, match="unique"):
        validator.validate(execution, [first, second])


def test_rejects_non_sequential_attempt_numbers(
    validator: ExecutionLifecycleValidator,
) -> None:
    attempt = make_attempt(attempt_number=2)
    execution = make_execution(current_attempt_id=attempt.id)

    with pytest.raises(ValueError, match="sequential"):
        validator.validate(execution, [attempt])


def test_rejects_missing_current_attempt(
    validator: ExecutionLifecycleValidator,
) -> None:
    execution = make_execution(current_attempt_id="missing-attempt")

    with pytest.raises(ValueError, match="current attempt"):
        validator.validate(execution, [])


def test_rejects_wrong_current_attempt(
    validator: ExecutionLifecycleValidator,
) -> None:
    attempt = make_attempt()
    execution = make_execution(current_attempt_id="attempt-2")

    with pytest.raises(ValueError, match="latest"):
        validator.validate(execution, [attempt])


def test_rejects_execution_status_mismatch(
    validator: ExecutionLifecycleValidator,
) -> None:
    attempt = make_attempt()
    execution = make_execution(
        status=ExecutionStatus.RUNNING,
        current_attempt_id=attempt.id,
    )

    with pytest.raises(ValueError, match="status"):
        validator.validate(execution, [attempt])


def test_rejects_initial_attempt_with_recovery_link(
    validator: ExecutionLifecycleValidator,
) -> None:
    attempt = make_attempt(recovered_from_attempt_id="previous-attempt")
    execution = make_execution(current_attempt_id=attempt.id)

    with pytest.raises(ValueError, match="initial"):
        validator.validate(execution, [attempt])


def test_rejects_recovery_from_non_interrupted_attempt(
    validator: ExecutionLifecycleValidator,
) -> None:
    first = make_attempt(
        status=AttemptStatus.FAILED,
        started_at=CREATED_AT + timedelta(seconds=1),
        finished_at=CREATED_AT + timedelta(seconds=2),
    )
    second = make_attempt(
        id="attempt-2",
        attempt_number=2,
        created_at=CREATED_AT + timedelta(seconds=3),
        recovered_from_attempt_id=first.id,
    )
    execution = make_execution(current_attempt_id=second.id)

    with pytest.raises(ValueError, match="INTERRUPTED"):
        validator.validate(execution, [first, second])


def test_rejects_broken_recovery_chain(
    validator: ExecutionLifecycleValidator,
) -> None:
    first = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=CREATED_AT + timedelta(seconds=1),
        finished_at=CREATED_AT + timedelta(seconds=2),
    )
    second = make_attempt(
        id="attempt-2",
        attempt_number=2,
        status=AttemptStatus.PENDING,
        created_at=CREATED_AT + timedelta(seconds=3),
        recovered_from_attempt_id="wrong-attempt",
    )
    execution = make_execution(current_attempt_id=second.id)

    with pytest.raises(ValueError, match="previous attempt"):
        validator.validate(execution, [first, second])


def test_rejects_non_pending_execution_without_attempts(
    validator: ExecutionLifecycleValidator,
) -> None:
    execution = make_execution(status=ExecutionStatus.RUNNING)

    with pytest.raises(ValueError, match="no attempts"):
        validator.validate(execution, [])


def test_rejects_initial_attempt_created_before_execution(
    validator: ExecutionLifecycleValidator,
) -> None:
    execution = make_execution()
    attempt = make_attempt(
        created_at=CREATED_AT - timedelta(seconds=1),
    )
    execution = execution.model_copy(
        update={"current_attempt_id": attempt.id},
    )

    with pytest.raises(ValueError, match="before the execution"):
        validator.validate(execution, [attempt])


def test_rejects_duplicate_attempt_numbers(
    validator: ExecutionLifecycleValidator,
) -> None:
    first = make_attempt()
    second = make_attempt(
        id="attempt-2",
        attempt_number=1,
    )
    execution = make_execution(current_attempt_id=second.id)

    with pytest.raises(ValueError, match="unique"):
        validator.validate(execution, [first, second])


def test_rejects_recovery_created_before_previous_attempt_finishes(
    validator: ExecutionLifecycleValidator,
) -> None:
    first = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=CREATED_AT + timedelta(seconds=1),
        finished_at=CREATED_AT + timedelta(seconds=5),
    )
    second = make_attempt(
        id="attempt-2",
        attempt_number=2,
        status=AttemptStatus.PENDING,
        created_at=CREATED_AT + timedelta(seconds=3),
        recovered_from_attempt_id=first.id,
    )
    execution = make_execution(current_attempt_id=second.id)

    with pytest.raises(ValueError, match="before the previous"):
        validator.validate(execution, [first, second])
