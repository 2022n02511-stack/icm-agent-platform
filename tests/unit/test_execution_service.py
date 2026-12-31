"""Tests for the execution lifecycle service."""

from datetime import UTC, datetime, timedelta

import pytest

from icm_platform.domain.execution_services.executions import (
    ExecutionService,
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

    status = values["status"]
    if status == AttemptStatus.RUNNING:
        values.setdefault("started_at", CREATED_AT)
    elif status in {
        AttemptStatus.SUCCEEDED,
        AttemptStatus.FAILED,
        AttemptStatus.CANCELLED,
        AttemptStatus.INTERRUPTED,
    }:
        values.setdefault("started_at", CREATED_AT)
        values.setdefault("finished_at", CREATED_AT)

    return ExecutionAttempt.model_validate(values)


@pytest.fixture
def service() -> ExecutionService:
    return ExecutionService()


def test_creates_execution(service: ExecutionService) -> None:
    execution = service.create(
        execution_id="execution-1",
        initiated_by_principal_id=PrincipalId("principal-1"),
        request=make_request(),
        created_at=CREATED_AT,
    )

    assert execution.id == "execution-1"
    assert execution.status is ExecutionStatus.PENDING
    assert execution.current_attempt_id is None


def test_attaches_initial_attempt(service: ExecutionService) -> None:
    execution = make_execution()
    attempt = make_attempt()

    updated = service.attach_initial_attempt(execution, attempt)

    assert updated.current_attempt_id == attempt.id
    assert updated.status is ExecutionStatus.PENDING
    assert execution.current_attempt_id is None


def test_rejects_initial_attempt_from_another_execution(
    service: ExecutionService,
) -> None:
    execution = make_execution()
    attempt = make_attempt(execution_id="execution-2")

    with pytest.raises(ValueError, match="execution"):
        service.attach_initial_attempt(execution, attempt)


def test_rejects_non_initial_attempt(
    service: ExecutionService,
) -> None:
    execution = make_execution()
    attempt = make_attempt(attempt_number=2)

    with pytest.raises(ValueError, match="initial"):
        service.attach_initial_attempt(execution, attempt)


def test_starts_execution_and_attempt(
    service: ExecutionService,
) -> None:
    execution = make_execution(current_attempt_id="attempt-1")
    attempt = make_attempt()

    updated_execution, updated_attempt = service.start(
        execution,
        attempt,
        started_at=CREATED_AT + timedelta(seconds=1),
    )

    assert updated_execution.status is ExecutionStatus.RUNNING
    assert updated_execution.current_attempt_id == attempt.id
    assert updated_attempt.status is AttemptStatus.RUNNING
    assert updated_attempt.started_at == CREATED_AT + timedelta(seconds=1)


def test_rejects_starting_non_current_attempt(
    service: ExecutionService,
) -> None:
    execution = make_execution(current_attempt_id="attempt-2")
    attempt = make_attempt()

    with pytest.raises(ValueError, match="current attempt"):
        service.start(
            execution,
            attempt,
            started_at=CREATED_AT + timedelta(seconds=1),
        )


def test_rejects_starting_execution_in_invalid_state(
    service: ExecutionService,
) -> None:
    execution = make_execution(
        status=ExecutionStatus.SUCCEEDED,
        current_attempt_id="attempt-1",
    )

    with pytest.raises(ValueError, match="PENDING"):
        service.start(
            execution,
            make_attempt(),
            started_at=CREATED_AT + timedelta(seconds=1),
        )


@pytest.mark.parametrize(
    ("attempt_status", "execution_status"),
    [
        (AttemptStatus.SUCCEEDED, ExecutionStatus.SUCCEEDED),
        (AttemptStatus.FAILED, ExecutionStatus.FAILED),
        (AttemptStatus.CANCELLED, ExecutionStatus.CANCELLED),
        (AttemptStatus.INTERRUPTED, ExecutionStatus.INTERRUPTED),
    ],
)
def test_finishes_execution_and_attempt(
    service: ExecutionService,
    attempt_status: AttemptStatus,
    execution_status: ExecutionStatus,
) -> None:
    execution = make_execution(
        status=ExecutionStatus.RUNNING,
        current_attempt_id="attempt-1",
    )
    attempt = make_attempt(
        status=AttemptStatus.RUNNING,
        started_at=CREATED_AT + timedelta(seconds=1),
    )

    updated_execution, updated_attempt = service.finish(
        execution,
        attempt,
        status=attempt_status,
        finished_at=CREATED_AT + timedelta(seconds=2),
    )

    assert updated_execution.status is execution_status
    assert updated_execution.current_attempt_id == attempt.id
    assert updated_attempt.status is attempt_status
    assert updated_attempt.finished_at == CREATED_AT + timedelta(seconds=2)


def test_rejects_mismatched_execution_and_attempt_status(
    service: ExecutionService,
) -> None:
    execution = make_execution(
        status=ExecutionStatus.PENDING,
        current_attempt_id="attempt-1",
    )
    attempt = make_attempt(status=AttemptStatus.RUNNING)

    with pytest.raises(ValueError, match="RUNNING"):
        service.finish(
            execution,
            attempt,
            status=AttemptStatus.SUCCEEDED,
            finished_at=CREATED_AT + timedelta(seconds=2),
        )


def test_rejects_finishing_non_current_attempt(
    service: ExecutionService,
) -> None:
    execution = make_execution(
        status=ExecutionStatus.RUNNING,
        current_attempt_id="attempt-2",
    )
    attempt = make_attempt(
        status=AttemptStatus.RUNNING,
        started_at=CREATED_AT + timedelta(seconds=1),
    )

    with pytest.raises(ValueError, match="current attempt"):
        service.finish(
            execution,
            attempt,
            status=AttemptStatus.SUCCEEDED,
            finished_at=CREATED_AT + timedelta(seconds=2),
        )


def test_recovers_execution(
    service: ExecutionService,
) -> None:
    execution = make_execution(
        status=ExecutionStatus.INTERRUPTED,
        current_attempt_id="attempt-1",
    )
    interrupted = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=CREATED_AT + timedelta(seconds=1),
        finished_at=CREATED_AT + timedelta(seconds=2),
    )

    updated_execution, recovered = service.recover(
        execution,
        [interrupted],
        interrupted_attempt_id=interrupted.id,
        new_execution_id="execution-2",
        new_attempt_id="attempt-2",
        created_at=CREATED_AT + timedelta(seconds=3),
    )

    assert updated_execution.id == "execution-2"
    assert updated_execution.recovered_from_execution_id == execution.id
    assert updated_execution.status == ExecutionStatus.PENDING
    assert updated_execution.current_attempt_id == recovered.id

    assert recovered.execution_id == updated_execution.id
    assert recovered.attempt_number == 1
    assert recovered.status == AttemptStatus.PENDING
    assert recovered.recovered_from_attempt_id is None

    assert execution.id == "execution-1"
    assert execution.status == ExecutionStatus.INTERRUPTED
    assert execution.current_attempt_id == interrupted.id


def test_rejects_recovery_of_non_interrupted_execution(
    service: ExecutionService,
) -> None:
    execution = make_execution(
        status=ExecutionStatus.FAILED,
        current_attempt_id="attempt-1",
    )
    interrupted = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=CREATED_AT + timedelta(seconds=1),
        finished_at=CREATED_AT + timedelta(seconds=2),
    )

    with pytest.raises(ValueError, match="INTERRUPTED"):
        service.recover(
            execution,
            [interrupted],
            interrupted_attempt_id=interrupted.id,
            new_execution_id="execution-2",
            new_attempt_id="attempt-2",
            created_at=CREATED_AT + timedelta(seconds=3),
        )


def test_rejects_recovery_with_wrong_current_attempt(
    service: ExecutionService,
) -> None:
    execution = make_execution(
        status=ExecutionStatus.INTERRUPTED,
        current_attempt_id="attempt-2",
    )
    interrupted = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=CREATED_AT + timedelta(seconds=1),
        finished_at=CREATED_AT + timedelta(seconds=2),
    )

    with pytest.raises(ValueError, match="current attempt"):
        service.recover(
            execution,
            [interrupted],
            interrupted_attempt_id=interrupted.id,
            new_execution_id="execution-2",
            new_attempt_id="attempt-3",
            created_at=CREATED_AT + timedelta(seconds=3),
        )


def test_preserves_original_execution_and_attempt(
    service: ExecutionService,
) -> None:
    execution = make_execution(current_attempt_id="attempt-1")
    attempt = make_attempt()

    original_execution = execution.model_dump()
    original_attempt = attempt.model_dump()

    service.start(
        execution,
        attempt,
        started_at=CREATED_AT + timedelta(seconds=1),
    )

    assert execution.model_dump() == original_execution
    assert attempt.model_dump() == original_attempt


def test_rejects_initial_attempt_created_before_execution(
    service: ExecutionService,
) -> None:
    execution = make_execution()
    attempt = make_attempt(
        created_at=CREATED_AT - timedelta(seconds=1),
    )

    with pytest.raises(ValueError, match="before the execution"):
        service.attach_initial_attempt(execution, attempt)


def test_rejects_initial_attempt_with_recovery_link(
    service: ExecutionService,
) -> None:
    execution = make_execution()
    attempt = make_attempt(
        recovered_from_attempt_id="previous-attempt",
    )

    with pytest.raises(ValueError, match="recovery"):
        service.attach_initial_attempt(execution, attempt)
