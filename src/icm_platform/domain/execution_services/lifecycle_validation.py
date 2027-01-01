"""Execution lifecycle history validation."""

from collections.abc import Sequence

from icm_platform.domain.executions.models import (
    AttemptStatus,
    Execution,
    ExecutionAttempt,
    ExecutionStatus,
)

_ATTEMPT_TO_EXECUTION_STATUS = {
    AttemptStatus.PENDING: ExecutionStatus.PENDING,
    AttemptStatus.RUNNING: ExecutionStatus.RUNNING,
    AttemptStatus.SUSPENDED: ExecutionStatus.SUSPENDED,
    AttemptStatus.SUCCEEDED: ExecutionStatus.SUCCEEDED,
    AttemptStatus.FAILED: ExecutionStatus.FAILED,
    AttemptStatus.CANCELLED: ExecutionStatus.CANCELLED,
    AttemptStatus.INTERRUPTED: ExecutionStatus.INTERRUPTED,
}


class ExecutionLifecycleValidator:
    """Validate consistency between an execution and its attempt history."""

    def validate(
        self,
        execution: Execution,
        attempts: Sequence[ExecutionAttempt],
    ) -> None:
        """Validate execution identity, attempt history, and lifecycle state."""
        if not attempts:
            if execution.status != ExecutionStatus.PENDING:
                raise ValueError("An execution with no attempts must remain PENDING.")

            if execution.current_attempt_id is not None:
                raise ValueError(
                    "An execution with no attempts cannot have a current attempt."
                )

            return

        execution_ids = {attempt.execution_id for attempt in attempts}
        if execution_ids != {execution.id}:
            raise ValueError("All attempts must belong to the same execution.")

        attempt_ids = [attempt.id for attempt in attempts]
        if len(attempt_ids) != len(set(attempt_ids)):
            raise ValueError("Attempt IDs must be unique.")

        attempt_numbers = [attempt.attempt_number for attempt in attempts]
        if len(attempt_numbers) != len(set(attempt_numbers)):
            raise ValueError("Attempt numbers must be unique.")

        expected_numbers = set(range(1, len(attempts) + 1))
        if set(attempt_numbers) != expected_numbers:
            raise ValueError("Attempt numbers must be sequential from 1.")

        ordered = sorted(attempts, key=lambda attempt: attempt.attempt_number)

        first = ordered[0]
        if first.created_at < execution.created_at:
            raise ValueError("Initial attempt cannot be created before the execution.")
        if first.recovered_from_attempt_id is not None:
            raise ValueError("The initial attempt cannot have a recovery link.")

        for previous, current in zip(ordered, ordered[1:], strict=False):
            if previous.status != AttemptStatus.INTERRUPTED:
                raise ValueError(
                    "Only an INTERRUPTED attempt can have a previous attempt."
                )

            if previous.finished_at is None:
                raise ValueError(
                    "Previous interrupted attempt must have a finish timestamp."
                )

            if current.recovered_from_attempt_id != previous.id:
                raise ValueError("Recovery chain must reference the previous attempt.")

            if current.created_at < previous.finished_at:
                raise ValueError(
                    "Recovery attempt cannot be created before the previous "
                    "attempt finishes."
                )

        latest = ordered[-1]

        if execution.current_attempt_id != latest.id:
            raise ValueError(
                "Execution current attempt must reference the latest attempt."
            )

        expected_status = _ATTEMPT_TO_EXECUTION_STATUS[latest.status]
        if execution.status != expected_status:
            raise ValueError("Execution status must match the current attempt status.")
