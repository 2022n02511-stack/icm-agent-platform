"""Tests for execution event history validation."""

from datetime import UTC, datetime

import pytest

from icm_platform.domain.event_services import ExecutionEventService
from icm_platform.domain.events import ExecutionEvent, ExecutionEventType
from icm_platform.domain.executions import AttemptStatus, ExecutionAttempt

EVENT_TIMESTAMP = datetime(2026, 12, 25, tzinfo=UTC)


def make_attempt(**overrides: object) -> ExecutionAttempt:
    values: dict[str, object] = {
        "id": "attempt-1",
        "execution_id": "execution-1",
        "attempt_number": 1,
        "created_at": EVENT_TIMESTAMP,
    }
    values.update(overrides)

    status = values.get("status", AttemptStatus.PENDING)
    if status == AttemptStatus.RUNNING:
        values.setdefault("started_at", EVENT_TIMESTAMP)
    elif status in {
        AttemptStatus.SUCCEEDED,
        AttemptStatus.FAILED,
        AttemptStatus.CANCELLED,
        AttemptStatus.INTERRUPTED,
    }:
        values.setdefault("started_at", EVENT_TIMESTAMP)
        values.setdefault("finished_at", EVENT_TIMESTAMP)

    return ExecutionAttempt.model_validate(values)


def make_event(**overrides: object) -> ExecutionEvent:
    values: dict[str, object] = {
        "id": "event-1",
        "execution_id": "execution-1",
        "attempt_id": "attempt-1",
        "sequence": 1,
        "event_type": ExecutionEventType.OUTPUT,
        "timestamp": EVENT_TIMESTAMP,
        "payload": {"content": "Agent output"},
    }
    values.update(overrides)
    return ExecutionEvent.model_validate(values)


def test_validates_empty_history() -> None:
    service = ExecutionEventService()
    service.validate_history([], [])


def test_validates_single_event() -> None:
    service = ExecutionEventService()
    service.validate_history(
        [make_event(event_type=ExecutionEventType.ATTEMPT_STARTED)],
        [make_attempt(status=AttemptStatus.RUNNING)],
    )


def test_validates_contiguous_sequence_numbers() -> None:
    service = ExecutionEventService()
    service.validate_history(
        [
            make_event(
                id="event-1",
                sequence=1,
                event_type=ExecutionEventType.ATTEMPT_STARTED,
            ),
            make_event(id="event-2", sequence=2),
            make_event(id="event-3", sequence=3),
            make_event(id="event-4", sequence=4),
        ],
        [make_attempt(status=AttemptStatus.RUNNING)],
    )


def test_validates_events_supplied_out_of_sequence_order() -> None:
    service = ExecutionEventService()
    service.validate_history(
        [
            make_event(id="event-2", sequence=2),
            make_event(
                id="event-1",
                sequence=1,
                event_type=ExecutionEventType.ATTEMPT_STARTED,
            ),
        ],
        [make_attempt(status=AttemptStatus.RUNNING)],
    )


def test_rejects_duplicate_event_ids() -> None:
    service = ExecutionEventService()

    with pytest.raises(ValueError, match="event ID"):
        service.validate_history(
            [
                make_event(id="event-1", sequence=1),
                make_event(id="event-1", sequence=2),
            ],
            [make_attempt()],
        )


def test_rejects_duplicate_sequence_numbers() -> None:
    service = ExecutionEventService()

    with pytest.raises(ValueError, match="sequence"):
        service.validate_history(
            [
                make_event(id="event-1", sequence=1),
                make_event(id="event-2", sequence=1),
            ],
            [make_attempt()],
        )


def test_rejects_sequence_gaps() -> None:
    service = ExecutionEventService()

    with pytest.raises(ValueError, match="contiguous"):
        service.validate_history(
            [
                make_event(id="event-1", sequence=1),
                make_event(id="event-3", sequence=3),
            ],
            [make_attempt()],
        )


def test_rejects_sequence_that_does_not_start_at_one() -> None:
    service = ExecutionEventService()

    with pytest.raises(ValueError, match="contiguous"):
        service.validate_history(
            [make_event(sequence=2)],
            [make_attempt()],
        )


def test_rejects_event_with_unknown_attempt() -> None:
    service = ExecutionEventService()

    with pytest.raises(ValueError, match="attempt"):
        service.validate_history(
            [make_event(attempt_id="unknown-attempt")],
            [make_attempt()],
        )


def test_rejects_event_execution_mismatch() -> None:
    service = ExecutionEventService()

    with pytest.raises(ValueError, match="execution"):
        service.validate_history(
            [make_event(execution_id="another-execution")],
            [make_attempt()],
        )


def test_rejects_attempts_from_different_executions() -> None:
    service = ExecutionEventService()

    with pytest.raises(ValueError, match="execution"):
        service.validate_history(
            [],
            [
                make_attempt(),
                make_attempt(
                    id="attempt-2",
                    execution_id="another-execution",
                    attempt_number=2,
                ),
            ],
        )


def test_rejects_duplicate_attempt_ids() -> None:
    service = ExecutionEventService()

    with pytest.raises(ValueError, match="attempt ID"):
        service.validate_history(
            [],
            [
                make_attempt(),
                make_attempt(attempt_number=2),
            ],
        )


@pytest.mark.parametrize(
    ("status", "terminal_type"),
    [
        (AttemptStatus.SUCCEEDED, ExecutionEventType.ATTEMPT_SUCCEEDED),
        (AttemptStatus.FAILED, ExecutionEventType.ATTEMPT_FAILED),
        (AttemptStatus.CANCELLED, ExecutionEventType.ATTEMPT_CANCELLED),
        (AttemptStatus.INTERRUPTED, ExecutionEventType.ATTEMPT_INTERRUPTED),
    ],
)
def test_accepts_one_terminal_event(
    status: AttemptStatus,
    terminal_type: ExecutionEventType,
) -> None:
    service = ExecutionEventService()
    service.validate_history(
        [
            make_event(
                id="event-1",
                sequence=1,
                event_type=ExecutionEventType.ATTEMPT_STARTED,
            ),
            make_event(
                id="event-2",
                sequence=2,
                event_type=ExecutionEventType.OUTPUT,
            ),
            make_event(
                id="event-3",
                sequence=3,
                event_type=terminal_type,
            ),
        ],
        [make_attempt(status=status)],
    )


def test_rejects_multiple_terminal_events_for_attempt() -> None:
    service = ExecutionEventService()

    with pytest.raises(ValueError, match="terminal"):
        service.validate_history(
            [
                make_event(
                    id="event-1",
                    sequence=1,
                    event_type=ExecutionEventType.ATTEMPT_FAILED,
                ),
                make_event(
                    id="event-2",
                    sequence=2,
                    event_type=ExecutionEventType.ATTEMPT_SUCCEEDED,
                ),
            ],
            [make_attempt()],
        )


def test_rejects_event_after_terminal_event() -> None:
    service = ExecutionEventService()

    with pytest.raises(ValueError, match="terminal"):
        service.validate_history(
            [
                make_event(
                    id="event-1",
                    sequence=1,
                    event_type=ExecutionEventType.ATTEMPT_INTERRUPTED,
                ),
                make_event(
                    id="event-2",
                    sequence=2,
                    event_type=ExecutionEventType.OUTPUT,
                ),
            ],
            [make_attempt()],
        )


def test_accepts_new_attempt_after_previous_attempt_is_interrupted() -> None:
    service = ExecutionEventService()

    service.validate_history(
        [
            make_event(
                id="event-1",
                attempt_id="attempt-1",
                sequence=1,
                event_type=ExecutionEventType.ATTEMPT_STARTED,
            ),
            make_event(
                id="event-2",
                attempt_id="attempt-1",
                sequence=2,
                event_type=ExecutionEventType.ATTEMPT_INTERRUPTED,
            ),
            make_event(
                id="event-3",
                attempt_id="attempt-2",
                sequence=3,
                event_type=ExecutionEventType.ATTEMPT_STARTED,
            ),
            make_event(
                id="event-4",
                attempt_id="attempt-2",
                sequence=4,
                event_type=ExecutionEventType.OUTPUT,
            ),
        ],
        [
            make_attempt(status=AttemptStatus.INTERRUPTED),
            make_attempt(
                id="attempt-2",
                attempt_number=2,
                status=AttemptStatus.RUNNING,
                started_at=EVENT_TIMESTAMP,
                recovered_from_attempt_id="attempt-1",
            ),
        ],
    )


def test_accepts_pending_attempt_without_events() -> None:
    service = ExecutionEventService()

    service.validate_history(
        [],
        [make_attempt(status=AttemptStatus.PENDING)],
    )


def test_rejects_running_attempt_without_started_event() -> None:
    service = ExecutionEventService()

    with pytest.raises(ValueError, match="started"):
        service.validate_history(
            [
                make_event(event_type=ExecutionEventType.OUTPUT),
            ],
            [make_attempt(status=AttemptStatus.RUNNING)],
        )


def test_accepts_running_attempt_with_started_event_and_activity() -> None:
    service = ExecutionEventService()

    service.validate_history(
        [
            make_event(
                id="event-1",
                sequence=1,
                event_type=ExecutionEventType.ATTEMPT_STARTED,
            ),
            make_event(
                id="event-2",
                sequence=2,
                event_type=ExecutionEventType.OUTPUT,
            ),
        ],
        [make_attempt(status=AttemptStatus.RUNNING)],
    )


@pytest.mark.parametrize(
    ("status", "terminal_type"),
    [
        (AttemptStatus.SUCCEEDED, ExecutionEventType.ATTEMPT_SUCCEEDED),
        (AttemptStatus.FAILED, ExecutionEventType.ATTEMPT_FAILED),
        (AttemptStatus.CANCELLED, ExecutionEventType.ATTEMPT_CANCELLED),
        (AttemptStatus.INTERRUPTED, ExecutionEventType.ATTEMPT_INTERRUPTED),
    ],
)
def test_accepts_matching_terminal_event(
    status: AttemptStatus,
    terminal_type: ExecutionEventType,
) -> None:
    service = ExecutionEventService()

    service.validate_history(
        [
            make_event(
                id="event-1",
                sequence=1,
                event_type=ExecutionEventType.ATTEMPT_STARTED,
            ),
            make_event(
                id="event-2",
                sequence=2,
                event_type=terminal_type,
            ),
        ],
        [make_attempt(status=status)],
    )


def test_rejects_terminal_event_that_does_not_match_attempt_status() -> None:
    service = ExecutionEventService()

    with pytest.raises(ValueError, match="status"):
        service.validate_history(
            [
                make_event(
                    id="event-1",
                    sequence=1,
                    event_type=ExecutionEventType.ATTEMPT_STARTED,
                ),
                make_event(
                    id="event-2",
                    sequence=2,
                    event_type=ExecutionEventType.ATTEMPT_SUCCEEDED,
                ),
            ],
            [make_attempt(status=AttemptStatus.FAILED)],
        )
