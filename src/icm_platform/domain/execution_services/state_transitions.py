"""Execution and attempt state transition policies."""

from icm_platform.domain.executions.models import (
    AttemptStatus,
    ExecutionStatus,
)


class ExecutionStateTransitionPolicy:
    """Validate legal execution and attempt state transitions."""

    _EXECUTION_TRANSITIONS = {
        ExecutionStatus.PENDING: frozenset({ExecutionStatus.RUNNING}),
        ExecutionStatus.RUNNING: frozenset(
            {
                ExecutionStatus.SUSPENDED,
                ExecutionStatus.SUCCEEDED,
                ExecutionStatus.FAILED,
                ExecutionStatus.CANCELLED,
                ExecutionStatus.INTERRUPTED,
            }
        ),
        ExecutionStatus.SUSPENDED: frozenset({ExecutionStatus.RUNNING}),
        ExecutionStatus.INTERRUPTED: frozenset({ExecutionStatus.PENDING}),
        ExecutionStatus.SUCCEEDED: frozenset(),
        ExecutionStatus.FAILED: frozenset(),
        ExecutionStatus.CANCELLED: frozenset(),
    }

    _ATTEMPT_TRANSITIONS = {
        AttemptStatus.PENDING: frozenset({AttemptStatus.RUNNING}),
        AttemptStatus.RUNNING: frozenset(
            {
                AttemptStatus.SUSPENDED,
                AttemptStatus.SUCCEEDED,
                AttemptStatus.FAILED,
                AttemptStatus.CANCELLED,
                AttemptStatus.INTERRUPTED,
            }
        ),
        AttemptStatus.SUSPENDED: frozenset({AttemptStatus.RUNNING}),
        AttemptStatus.SUCCEEDED: frozenset(),
        AttemptStatus.FAILED: frozenset(),
        AttemptStatus.CANCELLED: frozenset(),
        AttemptStatus.INTERRUPTED: frozenset(),
    }

    def validate_execution_transition(
        self,
        current: ExecutionStatus,
        target: ExecutionStatus,
    ) -> None:
        """Raise ValueError when an execution transition is not permitted."""
        if target not in self._EXECUTION_TRANSITIONS[current]:
            raise ValueError(
                f"Invalid execution transition: {current.value} -> {target.value}."
            )

    def validate_attempt_transition(
        self,
        current: AttemptStatus,
        target: AttemptStatus,
    ) -> None:
        """Raise ValueError when an attempt transition is not permitted."""
        if target not in self._ATTEMPT_TRANSITIONS[current]:
            raise ValueError(
                f"Invalid attempt transition: {current.value} -> {target.value}."
            )
