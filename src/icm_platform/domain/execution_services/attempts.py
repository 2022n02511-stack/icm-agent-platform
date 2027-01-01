"""Execution attempt lifecycle service."""

from collections.abc import Sequence

from icm_platform.domain.executions.models import (
    AttemptStatus,
    ExecutionAttempt,
)
from icm_platform.domain.primitives import (
    ExecutionAttemptId,
    ExecutionId,
    Timestamp,
)

_TERMINAL_STATUSES = {
    AttemptStatus.SUCCEEDED,
    AttemptStatus.FAILED,
    AttemptStatus.CANCELLED,
    AttemptStatus.INTERRUPTED,
}


class ExecutionAttemptService:
    """Manage immutable execution attempt lifecycle transitions."""

    def create_initial(
        self,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        created_at: Timestamp,
    ) -> ExecutionAttempt:
        """Create the first pending attempt of an execution."""
        return ExecutionAttempt(
            id=attempt_id,
            execution_id=execution_id,
            attempt_number=1,
            status=AttemptStatus.PENDING,
            created_at=created_at,
        )

    def start(
        self,
        attempt: ExecutionAttempt,
        started_at: Timestamp,
    ) -> ExecutionAttempt:
        """Transition a pending attempt to running."""
        if attempt.status != AttemptStatus.PENDING:
            raise ValueError("Only a PENDING attempt can be started.")

        return ExecutionAttempt(
            id=attempt.id,
            execution_id=attempt.execution_id,
            attempt_number=attempt.attempt_number,
            status=AttemptStatus.RUNNING,
            created_at=attempt.created_at,
            started_at=started_at,
            recovered_from_attempt_id=attempt.recovered_from_attempt_id,
        )

    def suspend(
        self,
        attempt: ExecutionAttempt,
    ) -> ExecutionAttempt:
        """Suspend a running attempt without finishing it."""
        if attempt.status != AttemptStatus.RUNNING:
            raise ValueError("Only a RUNNING attempt can be suspended.")

        return ExecutionAttempt(
            id=attempt.id,
            execution_id=attempt.execution_id,
            attempt_number=attempt.attempt_number,
            status=AttemptStatus.SUSPENDED,
            created_at=attempt.created_at,
            started_at=attempt.started_at,
            recovered_from_attempt_id=attempt.recovered_from_attempt_id,
        )

    def resume(
        self,
        attempt: ExecutionAttempt,
    ) -> ExecutionAttempt:
        """Resume a suspended attempt without creating a new attempt."""
        if attempt.status != AttemptStatus.SUSPENDED:
            raise ValueError("Only a SUSPENDED attempt can be resumed.")

        return ExecutionAttempt(
            id=attempt.id,
            execution_id=attempt.execution_id,
            attempt_number=attempt.attempt_number,
            status=AttemptStatus.RUNNING,
            created_at=attempt.created_at,
            started_at=attempt.started_at,
            recovered_from_attempt_id=attempt.recovered_from_attempt_id,
        )

    def finish(
        self,
        attempt: ExecutionAttempt,
        status: AttemptStatus,
        finished_at: Timestamp,
    ) -> ExecutionAttempt:
        """Finish a running attempt with a terminal status."""
        if attempt.status != AttemptStatus.RUNNING:
            raise ValueError("Only a RUNNING attempt can be finished.")

        if status not in _TERMINAL_STATUSES:
            raise ValueError("Finish status must be terminal.")

        return ExecutionAttempt(
            id=attempt.id,
            execution_id=attempt.execution_id,
            attempt_number=attempt.attempt_number,
            status=status,
            created_at=attempt.created_at,
            started_at=attempt.started_at,
            finished_at=finished_at,
            recovered_from_attempt_id=attempt.recovered_from_attempt_id,
        )

    def recover(
        self,
        attempts: Sequence[ExecutionAttempt],
        interrupted_attempt_id: ExecutionAttemptId,
        new_attempt_id: ExecutionAttemptId,
        created_at: Timestamp,
    ) -> ExecutionAttempt:
        """Create a new pending attempt from the latest interrupted attempt."""
        if not attempts:
            raise ValueError("Execution history must not be empty.")

        execution_ids = {attempt.execution_id for attempt in attempts}
        if len(execution_ids) != 1:
            raise ValueError("All attempts must belong to the same execution.")

        attempt_ids = [attempt.id for attempt in attempts]
        if len(attempt_ids) != len(set(attempt_ids)):
            raise ValueError("Attempt IDs must be unique.")

        if new_attempt_id in attempt_ids:
            raise ValueError("New attempt ID must be unique.")

        attempt_numbers = [attempt.attempt_number for attempt in attempts]
        if len(attempt_numbers) != len(set(attempt_numbers)):
            raise ValueError("Attempt numbers must be unique.")

        expected_numbers = set(range(1, len(attempts) + 1))
        actual_numbers = set(attempt_numbers)

        if actual_numbers != expected_numbers:
            raise ValueError("Attempt numbers must be sequential.")

        first_attempt = min(attempts, key=lambda attempt: attempt.attempt_number)
        if first_attempt.recovered_from_attempt_id is not None:
            raise ValueError("The first attempt cannot have a recovery predecessor.")

        ordered_attempts = sorted(
            attempts,
            key=lambda attempt: attempt.attempt_number,
        )

        for previous, current in zip(
            ordered_attempts,
            ordered_attempts[1:],
            strict=False,
        ):
            if previous.status != AttemptStatus.INTERRUPTED:
                raise ValueError(
                    "Only an INTERRUPTED attempt can precede a recovery attempt."
                )

            if (
                previous.finished_at is None
                or current.created_at < previous.finished_at
            ):
                raise ValueError(
                    "Recovery attempt cannot be created before the previous "
                    "attempt finishes."
                )

            if current.recovered_from_attempt_id != previous.id:
                raise ValueError("Recovery chain must reference the previous attempt.")

        latest = ordered_attempts[-1]

        if latest.id != interrupted_attempt_id:
            raise ValueError("Only the latest attempt can be recovered.")

        if latest.status != AttemptStatus.INTERRUPTED:
            raise ValueError("Only an INTERRUPTED attempt can be recovered.")

        if latest.finished_at is None:
            raise ValueError("Interrupted attempt must have a finish timestamp.")

        if created_at < latest.finished_at:
            raise ValueError(
                "Recovery attempt cannot be created before the previous "
                "attempt finishes."
            )

        return ExecutionAttempt(
            id=new_attempt_id,
            execution_id=latest.execution_id,
            attempt_number=latest.attempt_number + 1,
            status=AttemptStatus.PENDING,
            created_at=created_at,
            recovered_from_attempt_id=latest.id,
        )
