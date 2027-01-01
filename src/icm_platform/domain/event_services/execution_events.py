"""Domain service for appending execution events."""

from collections.abc import Sequence

from icm_platform.domain.events import (
    ExecutionEvent,
    ExecutionEventDraft,
    ExecutionEventType,
)
from icm_platform.domain.executions import AttemptStatus, ExecutionAttempt

_TERMINAL_EVENT_TYPES = frozenset(
    {
        ExecutionEventType.ATTEMPT_SUCCEEDED,
        ExecutionEventType.ATTEMPT_FAILED,
        ExecutionEventType.ATTEMPT_CANCELLED,
        ExecutionEventType.ATTEMPT_INTERRUPTED,
    }
)


class ExecutionEventService:
    """Append immutable events with per-execution sequencing."""

    def append(
        self,
        existing_events: Sequence[ExecutionEvent],
        attempt: ExecutionAttempt,
        draft: ExecutionEventDraft,
    ) -> ExecutionEvent:
        """Validate and append a draft, assigning its execution sequence."""
        if draft.execution_id != attempt.execution_id:
            raise ValueError("Draft execution does not match the supplied attempt.")

        if draft.attempt_id != attempt.id:
            raise ValueError("Draft attempt does not match the supplied attempt.")

        execution_events = [
            event
            for event in existing_events
            if event.execution_id == attempt.execution_id
        ]

        for event in execution_events:
            if event.id == draft.id:
                candidate = self._build_event(draft, event.sequence)
                if candidate == event:
                    return event
                raise ValueError("Conflicting reuse of event ID.")

        attempt_events = [
            event for event in execution_events if event.attempt_id == attempt.id
        ]

        if any(event.event_type in _TERMINAL_EVENT_TYPES for event in attempt_events):
            raise ValueError(
                "Cannot append an event after the attempt's terminal event."
            )

        next_sequence = (
            max(
                (event.sequence for event in execution_events),
                default=0,
            )
            + 1
        )

        return self._build_event(draft, next_sequence)

    @staticmethod
    def _build_event(
        draft: ExecutionEventDraft,
        sequence: int,
    ) -> ExecutionEvent:
        """Build an immutable event from a draft and assigned sequence."""
        return ExecutionEvent(
            id=draft.id,
            execution_id=draft.execution_id,
            attempt_id=draft.attempt_id,
            correlation_id=draft.correlation_id,
            sequence=sequence,
            event_type=draft.event_type,
            timestamp=draft.timestamp,
            payload=draft.payload,
        )

    def validate_history(
        self,
        events: Sequence[ExecutionEvent],
        attempts: Sequence[ExecutionAttempt],
    ) -> None:
        """Validate the integrity of a complete execution event history."""
        attempt_by_id: dict[str, ExecutionAttempt] = {}

        for attempt in attempts:
            if attempt.id in attempt_by_id:
                raise ValueError("Duplicate attempt ID in execution history.")

            attempt_by_id[attempt.id] = attempt

        execution_ids = {attempt.execution_id for attempt in attempts}

        if len(execution_ids) > 1:
            raise ValueError("Attempts belong to different executions.")

        events_by_attempt: dict[str, list[ExecutionEvent]] = {
            attempt_id: [] for attempt_id in attempt_by_id
        }
        event_ids: set[str] = set()
        sequence_numbers: set[int] = set()
        terminal_attempts: set[str] = set()

        ordered_events = sorted(events, key=lambda event: event.sequence)

        for event in ordered_events:
            if event.id in event_ids:
                raise ValueError("Duplicate event ID in execution history.")

            event_ids.add(event.id)

            if event.sequence in sequence_numbers:
                raise ValueError("Duplicate sequence number in execution history.")

            sequence_numbers.add(event.sequence)

            event_attempt = attempt_by_id.get(event.attempt_id)

            if event_attempt is None:
                raise ValueError("Event references an unknown attempt.")

            if event.execution_id != event_attempt.execution_id:
                raise ValueError("Event execution does not match its attempt.")

            if event.execution_id not in execution_ids:
                raise ValueError("Event belongs to an unknown execution.")

            if event.attempt_id in terminal_attempts:
                raise ValueError("Event appears after its attempt's terminal event.")

            events_by_attempt[event.attempt_id].append(event)

            if event.event_type in _TERMINAL_EVENT_TYPES:
                terminal_attempts.add(event.attempt_id)

        expected_sequences = set(range(1, len(events) + 1))

        if sequence_numbers != expected_sequences:
            raise ValueError("Event sequence numbers must be contiguous from 1.")

        terminal_event_by_status = {
            AttemptStatus.SUCCEEDED: ExecutionEventType.ATTEMPT_SUCCEEDED,
            AttemptStatus.FAILED: ExecutionEventType.ATTEMPT_FAILED,
            AttemptStatus.CANCELLED: ExecutionEventType.ATTEMPT_CANCELLED,
            AttemptStatus.INTERRUPTED: ExecutionEventType.ATTEMPT_INTERRUPTED,
        }

        for attempt_id, attempt_events in events_by_attempt.items():
            attempt = attempt_by_id[attempt_id]
            start_events = [
                event
                for event in attempt_events
                if event.event_type == ExecutionEventType.ATTEMPT_STARTED
            ]
            terminal_events = [
                event
                for event in attempt_events
                if event.event_type in _TERMINAL_EVENT_TYPES
            ]

            if attempt.status == AttemptStatus.PENDING:
                if attempt_events:
                    raise ValueError("Pending attempt cannot have execution events.")
                continue

            if len(start_events) != 1:
                raise ValueError("Attempt must have exactly one started event.")

            if attempt.status in (
                AttemptStatus.RUNNING,
                AttemptStatus.SUSPENDED,
            ):
                if terminal_events:
                    raise ValueError(
                        "Running or suspended attempt cannot have a terminal event."
                    )
                continue

            expected_terminal = terminal_event_by_status.get(attempt.status)

            if expected_terminal is None:
                raise ValueError("Attempt has an unsupported lifecycle status.")

            if len(terminal_events) != 1:
                raise ValueError(
                    "Terminal attempt must have exactly one terminal event."
                )

            if terminal_events[0].event_type != expected_terminal:
                raise ValueError("Terminal event does not match attempt status.")

            if start_events[0].sequence >= terminal_events[0].sequence:
                raise ValueError("Started event must precede the terminal event.")

            if any(
                event.sequence <= start_events[0].sequence
                for event in attempt_events
                if event.event_type != ExecutionEventType.ATTEMPT_STARTED
            ):
                raise ValueError("Activity events must follow the started event.")
