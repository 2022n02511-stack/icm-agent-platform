from datetime import UTC, datetime, timedelta

import pytest

from icm_platform.domain.execution_services.attempts import (
    ExecutionAttemptService,
)
from icm_platform.domain.executions.models import (
    AttemptStatus,
    ExecutionAttempt,
)

NOW = datetime(2026, 12, 25, tzinfo=UTC)


def make_attempt(**overrides: object) -> ExecutionAttempt:
    values: dict[str, object] = {
        "id": "attempt-1",
        "execution_id": "execution-1",
        "attempt_number": 1,
        "status": AttemptStatus.PENDING,
        "created_at": NOW,
    }
    values.update(overrides)
    return ExecutionAttempt.model_validate(values)


@pytest.fixture
def service() -> ExecutionAttemptService:
    return ExecutionAttemptService()


def test_creates_initial_attempt(service: ExecutionAttemptService) -> None:
    attempt = service.create_initial(
        execution_id="execution-1",
        attempt_id="attempt-1",
        created_at=NOW,
    )

    assert attempt.id == "attempt-1"
    assert attempt.execution_id == "execution-1"
    assert attempt.attempt_number == 1
    assert attempt.status == AttemptStatus.PENDING
    assert attempt.started_at is None
    assert attempt.finished_at is None


def test_starts_pending_attempt(service: ExecutionAttemptService) -> None:
    attempt = make_attempt()

    started = service.start(attempt, started_at=NOW + timedelta(seconds=1))

    assert started.status == AttemptStatus.RUNNING
    assert started.started_at == NOW + timedelta(seconds=1)
    assert attempt.status == AttemptStatus.PENDING


def test_rejects_starting_non_pending_attempt(
    service: ExecutionAttemptService,
) -> None:
    attempt = make_attempt(
        status=AttemptStatus.RUNNING,
        started_at=NOW + timedelta(seconds=1),
    )

    with pytest.raises(ValueError, match="PENDING"):
        service.start(attempt, started_at=NOW + timedelta(seconds=1))


@pytest.mark.parametrize(
    "status",
    [
        AttemptStatus.SUCCEEDED,
        AttemptStatus.FAILED,
        AttemptStatus.CANCELLED,
        AttemptStatus.INTERRUPTED,
    ],
)
def test_finishes_running_attempt(
    service: ExecutionAttemptService,
    status: AttemptStatus,
) -> None:
    attempt = make_attempt(
        status=AttemptStatus.RUNNING,
        started_at=NOW + timedelta(seconds=1),
    )

    finished = service.finish(
        attempt,
        status=status,
        finished_at=NOW + timedelta(seconds=2),
    )

    assert finished.status == status
    assert finished.finished_at == NOW + timedelta(seconds=2)
    assert attempt.status == AttemptStatus.RUNNING
    assert attempt.finished_at is None


def test_rejects_finishing_pending_attempt(
    service: ExecutionAttemptService,
) -> None:
    with pytest.raises(ValueError, match="RUNNING"):
        service.finish(
            make_attempt(),
            status=AttemptStatus.SUCCEEDED,
            finished_at=NOW + timedelta(seconds=1),
        )


@pytest.mark.parametrize(
    "status",
    [AttemptStatus.PENDING, AttemptStatus.RUNNING],
)
def test_rejects_non_terminal_finish_status(
    service: ExecutionAttemptService,
    status: AttemptStatus,
) -> None:
    attempt = make_attempt(
        status=AttemptStatus.RUNNING,
        started_at=NOW + timedelta(seconds=1),
    )

    with pytest.raises(ValueError, match="terminal"):
        service.finish(
            attempt,
            status=status,
            finished_at=NOW + timedelta(seconds=2),
        )


def test_rejects_recovery_of_non_interrupted_attempt(
    service: ExecutionAttemptService,
) -> None:
    attempt = make_attempt(
        status=AttemptStatus.FAILED,
        started_at=NOW + timedelta(seconds=1),
        finished_at=NOW + timedelta(seconds=2),
    )

    with pytest.raises(ValueError, match="INTERRUPTED"):
        service.recover(
            [attempt],
            interrupted_attempt_id=attempt.id,
            new_attempt_id="attempt-2",
            created_at=NOW + timedelta(seconds=3),
        )


def test_recovers_interrupted_attempt(
    service: ExecutionAttemptService,
) -> None:
    interrupted = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=NOW + timedelta(seconds=1),
        finished_at=NOW + timedelta(seconds=2),
    )

    recovered = service.recover(
        [interrupted],
        interrupted_attempt_id=interrupted.id,
        new_attempt_id="attempt-2",
        created_at=NOW + timedelta(seconds=3),
    )

    assert recovered.id == "attempt-2"
    assert recovered.execution_id == interrupted.execution_id
    assert recovered.attempt_number == 2
    assert recovered.status == AttemptStatus.PENDING
    assert recovered.recovered_from_attempt_id == interrupted.id


def test_rejects_recovery_when_previous_attempt_is_not_latest(
    service: ExecutionAttemptService,
) -> None:
    first = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=NOW + timedelta(seconds=1),
        finished_at=NOW + timedelta(seconds=2),
    )
    second = make_attempt(
        id="attempt-2",
        attempt_number=2,
        status=AttemptStatus.INTERRUPTED,
        created_at=NOW + timedelta(seconds=3),
        started_at=NOW + timedelta(seconds=4),
        finished_at=NOW + timedelta(seconds=5),
        recovered_from_attempt_id=first.id,
    )

    with pytest.raises(ValueError, match="latest"):
        service.recover(
            [first, second],
            interrupted_attempt_id=first.id,
            new_attempt_id="attempt-3",
            created_at=NOW + timedelta(seconds=6),
        )


def test_rejects_duplicate_attempt_id_during_recovery(
    service: ExecutionAttemptService,
) -> None:
    interrupted = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=NOW + timedelta(seconds=1),
        finished_at=NOW + timedelta(seconds=2),
    )

    with pytest.raises(ValueError, match="unique"):
        service.recover(
            [interrupted],
            interrupted_attempt_id=interrupted.id,
            new_attempt_id=interrupted.id,
            created_at=NOW + timedelta(seconds=1),
        )


def test_rejects_attempts_from_different_executions(
    service: ExecutionAttemptService,
) -> None:
    first = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=NOW + timedelta(seconds=1),
        finished_at=NOW + timedelta(seconds=2),
    )
    second = make_attempt(
        id="attempt-2",
        execution_id="execution-2",
        attempt_number=2,
        status=AttemptStatus.INTERRUPTED,
        started_at=NOW + timedelta(seconds=1),
        finished_at=NOW + timedelta(seconds=2),
    )

    with pytest.raises(ValueError, match="execution"):
        service.recover(
            [first, second],
            interrupted_attempt_id=second.id,
            new_attempt_id="attempt-3",
            created_at=NOW + timedelta(seconds=1),
        )


def test_rejects_start_timestamp_before_creation(
    service: ExecutionAttemptService,
) -> None:
    with pytest.raises(ValueError, match="before it was created"):
        service.start(
            make_attempt(),
            started_at=NOW - timedelta(seconds=1),
        )


def test_rejects_finish_timestamp_before_start(
    service: ExecutionAttemptService,
) -> None:
    attempt = make_attempt(
        status=AttemptStatus.RUNNING,
        started_at=NOW + timedelta(seconds=2),
    )

    with pytest.raises(ValueError, match="before it was started"):
        service.finish(
            attempt,
            status=AttemptStatus.SUCCEEDED,
            finished_at=NOW + timedelta(seconds=1),
        )


def test_rejects_duplicate_attempt_numbers(
    service: ExecutionAttemptService,
) -> None:
    first = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=NOW + timedelta(seconds=1),
        finished_at=NOW + timedelta(seconds=2),
    )
    second = make_attempt(
        id="attempt-2",
        attempt_number=1,
        status=AttemptStatus.INTERRUPTED,
        started_at=NOW + timedelta(seconds=1),
        finished_at=NOW + timedelta(seconds=2),
    )

    with pytest.raises(ValueError, match="Attempt numbers must be unique"):
        service.recover(
            [first, second],
            interrupted_attempt_id=second.id,
            new_attempt_id="attempt-3",
            created_at=NOW + timedelta(seconds=1),
        )


def test_rejects_broken_recovery_chain(
    service: ExecutionAttemptService,
) -> None:
    first = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=NOW + timedelta(seconds=1),
        finished_at=NOW + timedelta(seconds=2),
    )
    second = make_attempt(
        id="attempt-2",
        attempt_number=2,
        status=AttemptStatus.INTERRUPTED,
        created_at=NOW + timedelta(seconds=3),
        started_at=NOW + timedelta(seconds=4),
        finished_at=NOW + timedelta(seconds=5),
        recovered_from_attempt_id="different-attempt",
    )

    with pytest.raises(ValueError, match="Recovery chain"):
        service.recover(
            [first, second],
            interrupted_attempt_id=second.id,
            new_attempt_id="attempt-3",
            created_at=NOW + timedelta(seconds=4),
        )


def test_rejects_recovery_timestamp_before_previous_finish(
    service: ExecutionAttemptService,
) -> None:
    interrupted = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=NOW + timedelta(seconds=1),
        finished_at=NOW + timedelta(seconds=3),
    )

    with pytest.raises(ValueError, match="before the previous"):
        service.recover(
            [interrupted],
            interrupted_attempt_id=interrupted.id,
            new_attempt_id="attempt-2",
            created_at=NOW + timedelta(seconds=2),
        )


def test_recovery_preserves_previous_attempt(
    service: ExecutionAttemptService,
) -> None:
    interrupted = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=NOW + timedelta(seconds=1),
        finished_at=NOW + timedelta(seconds=2),
    )

    original_dump = interrupted.model_dump()

    service.recover(
        [interrupted],
        interrupted_attempt_id=interrupted.id,
        new_attempt_id="attempt-2",
        created_at=NOW + timedelta(seconds=3),
    )

    assert interrupted.model_dump() == original_dump


@pytest.mark.parametrize(
    "overrides",
    [
        {"started_at": NOW + timedelta(seconds=1)},
        {"finished_at": NOW + timedelta(seconds=1)},
    ],
)
def test_rejects_pending_attempt_with_lifecycle_timestamps(
    overrides: dict[str, datetime],
) -> None:
    with pytest.raises(ValueError, match="Pending attempt"):
        make_attempt(**overrides)


def test_rejects_running_attempt_without_start_timestamp() -> None:
    with pytest.raises(ValueError, match="start timestamp"):
        make_attempt(status=AttemptStatus.RUNNING)


def test_rejects_running_attempt_with_finish_timestamp() -> None:
    with pytest.raises(ValueError, match="finish timestamp"):
        make_attempt(
            status=AttemptStatus.RUNNING,
            started_at=NOW + timedelta(seconds=1),
            finished_at=NOW + timedelta(seconds=2),
        )


@pytest.mark.parametrize(
    "status",
    [
        AttemptStatus.SUCCEEDED,
        AttemptStatus.FAILED,
        AttemptStatus.CANCELLED,
        AttemptStatus.INTERRUPTED,
    ],
)
def test_rejects_terminal_attempt_without_timestamps(
    status: AttemptStatus,
) -> None:
    with pytest.raises(ValueError, match="start and finish timestamps"):
        make_attempt(status=status)


def test_rejects_first_attempt_with_recovery_predecessor(
    service: ExecutionAttemptService,
) -> None:
    first = make_attempt(
        recovered_from_attempt_id="previous-attempt",
    )

    with pytest.raises(ValueError, match="first attempt"):
        service.recover(
            [first],
            interrupted_attempt_id=first.id,
            new_attempt_id="attempt-2",
            created_at=NOW + timedelta(seconds=3),
        )


def test_rejects_recovery_chain_with_non_interrupted_predecessor(
    service: ExecutionAttemptService,
) -> None:
    first = make_attempt(
        status=AttemptStatus.FAILED,
        started_at=NOW + timedelta(seconds=1),
        finished_at=NOW + timedelta(seconds=2),
    )
    second = make_attempt(
        id="attempt-2",
        attempt_number=2,
        status=AttemptStatus.INTERRUPTED,
        created_at=NOW + timedelta(seconds=3),
        started_at=NOW + timedelta(seconds=4),
        finished_at=NOW + timedelta(seconds=5),
        recovered_from_attempt_id=first.id,
    )

    with pytest.raises(ValueError, match="INTERRUPTED"):
        service.recover(
            [first, second],
            interrupted_attempt_id=second.id,
            new_attempt_id="attempt-3",
            created_at=NOW + timedelta(seconds=6),
        )


def test_rejects_history_without_first_attempt(
    service: ExecutionAttemptService,
) -> None:
    attempt = make_attempt(
        attempt_number=2,
        status=AttemptStatus.INTERRUPTED,
        started_at=NOW + timedelta(seconds=1),
        finished_at=NOW + timedelta(seconds=2),
    )

    with pytest.raises(ValueError, match="sequential"):
        service.recover(
            [attempt],
            interrupted_attempt_id=attempt.id,
            new_attempt_id="attempt-3",
            created_at=NOW + timedelta(seconds=3),
        )


def test_rejects_recovery_created_before_previous_attempt_finished(
    service: ExecutionAttemptService,
) -> None:
    first = make_attempt(
        status=AttemptStatus.INTERRUPTED,
        started_at=NOW + timedelta(seconds=1),
        finished_at=NOW + timedelta(seconds=3),
    )
    second = make_attempt(
        id="attempt-2",
        attempt_number=2,
        status=AttemptStatus.INTERRUPTED,
        created_at=NOW + timedelta(seconds=2),
        started_at=NOW + timedelta(seconds=4),
        finished_at=NOW + timedelta(seconds=5),
        recovered_from_attempt_id=first.id,
    )

    with pytest.raises(ValueError, match="before the previous"):
        service.recover(
            [first, second],
            interrupted_attempt_id=second.id,
            new_attempt_id="attempt-3",
            created_at=NOW + timedelta(seconds=6),
        )
