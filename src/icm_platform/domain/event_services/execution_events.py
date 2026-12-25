"""Domain service for appending execution events."""

from collections.abc import Sequence

from icm_platform.domain.events import (
    ExecutionEvent,
    ExecutionEventDraft,
    ExecutionEventType,
)
from icm_platform.domain.executions import ExecutionAttempt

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
