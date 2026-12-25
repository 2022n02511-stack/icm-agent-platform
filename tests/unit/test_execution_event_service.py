"""Tests for the execution event service."""

from datetime import UTC, datetime

import pytest

from icm_platform.domain.event_services import ExecutionEventService
from icm_platform.domain.events import ExecutionEventDraft, ExecutionEventType
from icm_platform.domain.executions import ExecutionAttempt

EVENT_TIMESTAMP = datetime(2026, 12, 25, tzinfo=UTC)


def make_attempt(**overrides: object) -> ExecutionAttempt:
    values: dict[str, object] = {
        "id": "attempt-1",
        "execution_id": "execution-1",
        "attempt_number": 1,
        "created_at": EVENT_TIMESTAMP,
    }
    values.update(overrides)
    return ExecutionAttempt.model_validate(values)


def make_draft(**overrides: object) -> ExecutionEventDraft:
    values: dict[str, object] = {
        "id": "event-1",
        "execution_id": "execution-1",
        "attempt_id": "attempt-1",
        "event_type": ExecutionEventType.OUTPUT,
        "timestamp": EVENT_TIMESTAMP,
        "payload": {"content": "Agent output"},
    }
    values.update(overrides)
    return ExecutionEventDraft.model_validate(values)


def test_append_assigns_first_sequence_number() -> None:
    service = ExecutionEventService()
    event = service.append([], make_attempt(), make_draft())

    assert event.sequence == 1


def test_append_increments_sequence_number() -> None:
    service = ExecutionEventService()
    attempt = make_attempt()

    first = service.append([], attempt, make_draft())
    second = service.append(
        [first],
        attempt,
        make_draft(id="event-2"),
    )

    assert first.sequence == 1
    assert second.sequence == 2


def test_sequence_continues_across_attempts() -> None:
    service = ExecutionEventService()
    first_attempt = make_attempt()
    first_event = service.append(
        [],
        first_attempt,
        make_draft(event_type=ExecutionEventType.ATTEMPT_INTERRUPTED),
    )

    second_attempt = make_attempt(
        id="attempt-2",
        attempt_number=2,
        recovered_from_attempt_id="attempt-1",
    )
    second_event = service.append(
        [first_event],
        second_attempt,
        make_draft(
            id="event-2",
            attempt_id="attempt-2",
        ),
    )

    assert first_event.sequence == 1
    assert second_event.sequence == 2


def test_append_rejects_execution_mismatch() -> None:
    service = ExecutionEventService()

    with pytest.raises(ValueError, match="execution"):
        service.append(
            [],
            make_attempt(),
            make_draft(execution_id="another-execution"),
        )


def test_append_rejects_attempt_mismatch() -> None:
    service = ExecutionEventService()

    with pytest.raises(ValueError, match="attempt"):
        service.append(
            [],
            make_attempt(),
            make_draft(attempt_id="another-attempt"),
        )


def test_append_ignores_identical_duplicate_event() -> None:
    service = ExecutionEventService()
    attempt = make_attempt()
    draft = make_draft()

    first = service.append([], attempt, draft)
    duplicate = service.append([first], attempt, draft)

    assert duplicate == first


def test_append_rejects_conflicting_event_id_reuse() -> None:
    service = ExecutionEventService()
    attempt = make_attempt()
    first = service.append([], attempt, make_draft())

    with pytest.raises(ValueError, match="event ID"):
        service.append(
            [first],
            attempt,
            make_draft(
                event_type=ExecutionEventType.TOOL_CALL,
                payload={"tool": "calculator"},
            ),
        )


@pytest.mark.parametrize(
    "terminal_type",
    [
        ExecutionEventType.ATTEMPT_SUCCEEDED,
        ExecutionEventType.ATTEMPT_FAILED,
        ExecutionEventType.ATTEMPT_CANCELLED,
        ExecutionEventType.ATTEMPT_INTERRUPTED,
    ],
)
def test_terminal_event_prevents_further_events(
    terminal_type: ExecutionEventType,
) -> None:
    service = ExecutionEventService()
    attempt = make_attempt()
    terminal = service.append(
        [],
        attempt,
        make_draft(event_type=terminal_type),
    )

    with pytest.raises(ValueError, match="terminal"):
        service.append(
            [terminal],
            attempt,
            make_draft(id="event-2"),
        )


def test_different_attempt_can_append_after_previous_attempt_terminates() -> None:
    service = ExecutionEventService()
    first_attempt = make_attempt()
    terminal = service.append(
        [],
        first_attempt,
        make_draft(event_type=ExecutionEventType.ATTEMPT_INTERRUPTED),
    )

    second_attempt = make_attempt(
        id="attempt-2",
        attempt_number=2,
        recovered_from_attempt_id="attempt-1",
    )
    event = service.append(
        [terminal],
        second_attempt,
        make_draft(id="event-2", attempt_id="attempt-2"),
    )

    assert event.sequence == 2
    assert event.attempt_id == "attempt-2"


def test_append_rejects_duplicate_terminal_event_for_attempt() -> None:
    service = ExecutionEventService()
    attempt = make_attempt()
    terminal = service.append(
        [],
        attempt,
        make_draft(event_type=ExecutionEventType.ATTEMPT_SUCCEEDED),
    )

    with pytest.raises(ValueError, match="terminal"):
        service.append(
            [terminal],
            attempt,
            make_draft(
                id="event-2",
                event_type=ExecutionEventType.ATTEMPT_FAILED,
            ),
        )


def test_append_rejects_events_from_another_execution_history() -> None:
    service = ExecutionEventService()
    attempt = make_attempt()

    unrelated = ExecutionEventDraft.model_validate(
        {
            "id": "event-other",
            "execution_id": "another-execution",
            "attempt_id": "another-attempt",
            "event_type": ExecutionEventType.OUTPUT,
            "timestamp": EVENT_TIMESTAMP,
            "payload": {},
        }
    )

    with pytest.raises(ValueError, match="execution"):
        service.append([], attempt, unrelated)
