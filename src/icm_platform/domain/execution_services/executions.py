"""Execution lifecycle coordination service."""

from collections.abc import Sequence

from icm_platform.domain.execution_services.attempts import (
    ExecutionAttemptService,
)
from icm_platform.domain.executions.models import (
    AttemptStatus,
    Execution,
    ExecutionAttempt,
    ExecutionRequest,
    ExecutionStatus,
)
from icm_platform.domain.primitives import (
    ExecutionAttemptId,
    ExecutionId,
    PrincipalId,
    Timestamp,
    ValidatedIdentifier,
)

_ATTEMPT_TO_EXECUTION_STATUS = {
    AttemptStatus.SUCCEEDED: ExecutionStatus.SUCCEEDED,
    AttemptStatus.FAILED: ExecutionStatus.FAILED,
    AttemptStatus.CANCELLED: ExecutionStatus.CANCELLED,
    AttemptStatus.INTERRUPTED: ExecutionStatus.INTERRUPTED,
}


class ExecutionService:
    """Coordinate immutable execution and attempt lifecycle transitions."""

    def __init__(
        self,
        attempt_service: ExecutionAttemptService | None = None,
    ) -> None:
        self._attempt_service = attempt_service or ExecutionAttemptService()

    def create(
        self,
        execution_id: ExecutionId,
        initiated_by_principal_id: ValidatedIdentifier[PrincipalId],
        request: ExecutionRequest,
        created_at: Timestamp,
        recovered_from_execution_id: ExecutionId | None = None,
    ) -> Execution:
        """Create a new pending execution, optionally linked to its predecessor."""
        return Execution(
            id=execution_id,
            initiated_by_principal_id=initiated_by_principal_id,
            request=request,
            created_at=created_at,
            recovered_from_execution_id=recovered_from_execution_id,
        )

    def attach_initial_attempt(
        self,
        execution: Execution,
        attempt: ExecutionAttempt,
    ) -> Execution:
        """Attach the initial pending attempt to an execution."""
        if execution.status != ExecutionStatus.PENDING:
            raise ValueError("Only a PENDING execution can receive an initial attempt.")

        if execution.current_attempt_id is not None:
            raise ValueError("Execution already has a current attempt.")

        if attempt.execution_id != execution.id:
            raise ValueError("Attempt belongs to a different execution.")

        if attempt.attempt_number != 1:
            raise ValueError("Only an initial attempt can be attached.")

        if attempt.created_at < execution.created_at:
            raise ValueError("Initial attempt cannot be created before the execution.")

        if attempt.recovered_from_attempt_id is not None:
            raise ValueError("Initial attempt cannot have a recovery link.")

        if attempt.status != AttemptStatus.PENDING:
            raise ValueError("Initial attempt must be PENDING.")

        return Execution(
            id=execution.id,
            initiated_by_principal_id=execution.initiated_by_principal_id,
            request=execution.request,
            created_at=execution.created_at,
            status=execution.status,
            current_attempt_id=attempt.id,
            recovered_from_execution_id=execution.recovered_from_execution_id,
        )

    def start(
        self,
        execution: Execution,
        attempt: ExecutionAttempt,
        started_at: Timestamp,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Start the current pending attempt and its execution."""
        if execution.status != ExecutionStatus.PENDING:
            raise ValueError("Only a PENDING execution can be started.")

        self._validate_current_attempt(execution, attempt)

        started_attempt = self._attempt_service.start(attempt, started_at)

        updated_execution = self._copy_execution(
            execution,
            status=ExecutionStatus.RUNNING,
        )

        return updated_execution, started_attempt

    def suspend(
        self,
        execution: Execution,
        attempt: ExecutionAttempt,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Suspend the current running execution and attempt."""
        if execution.status != ExecutionStatus.RUNNING:
            raise ValueError("Only a RUNNING execution can be suspended.")

        self._validate_current_attempt(execution, attempt)

        if attempt.status != AttemptStatus.RUNNING:
            raise ValueError("Current attempt must be RUNNING.")

        suspended_attempt = self._attempt_service.suspend(attempt)
        suspended_execution = self._copy_execution(
            execution,
            status=ExecutionStatus.SUSPENDED,
        )

        return suspended_execution, suspended_attempt

    def resume(
        self,
        execution: Execution,
        attempt: ExecutionAttempt,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Resume a suspended execution and its existing attempt."""
        if execution.status != ExecutionStatus.SUSPENDED:
            raise ValueError("Only a SUSPENDED execution can be resumed.")

        self._validate_current_attempt(execution, attempt)

        if attempt.status != AttemptStatus.SUSPENDED:
            raise ValueError("Current attempt must be SUSPENDED.")

        resumed_attempt = self._attempt_service.resume(attempt)
        resumed_execution = self._copy_execution(
            execution,
            status=ExecutionStatus.RUNNING,
        )

        return resumed_execution, resumed_attempt

    def finish(
        self,
        execution: Execution,
        attempt: ExecutionAttempt,
        status: AttemptStatus,
        finished_at: Timestamp,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Finish the current running attempt and its execution."""
        if execution.status != ExecutionStatus.RUNNING:
            raise ValueError("Only a RUNNING execution can be finished.")

        self._validate_current_attempt(execution, attempt)

        if attempt.status != AttemptStatus.RUNNING:
            raise ValueError("Current attempt must be RUNNING.")

        execution_status = _ATTEMPT_TO_EXECUTION_STATUS.get(status)
        if execution_status is None:
            raise ValueError("Attempt finish status must be terminal.")

        finished_attempt = self._attempt_service.finish(
            attempt,
            status=status,
            finished_at=finished_at,
        )

        updated_execution = self._copy_execution(
            execution,
            status=execution_status,
        )

        return updated_execution, finished_attempt

    def recover(
        self,
        execution: Execution,
        attempts: Sequence[ExecutionAttempt],
        interrupted_attempt_id: ExecutionAttemptId,
        new_execution_id: ExecutionId,
        new_attempt_id: ExecutionAttemptId,
        created_at: Timestamp,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Create a new execution linked to an interrupted execution."""
        if execution.status != ExecutionStatus.INTERRUPTED:
            raise ValueError("Only an INTERRUPTED execution can be recovered.")

        if execution.current_attempt_id != interrupted_attempt_id:
            raise ValueError("Recovery must use the current attempt.")

        interrupted = next(
            (attempt for attempt in attempts if attempt.id == interrupted_attempt_id),
            None,
        )

        if interrupted is None:
            raise ValueError("Current attempt is missing from execution history.")

        if interrupted.execution_id != execution.id:
            raise ValueError("Attempt belongs to a different execution.")

        if interrupted.status != AttemptStatus.INTERRUPTED:
            raise ValueError("Only an INTERRUPTED attempt can be recovered.")

        if interrupted.finished_at is None:
            raise ValueError("Interrupted attempt must have a finish timestamp.")

        if created_at < interrupted.finished_at:
            raise ValueError(
                "Recovery execution cannot be created before the previous "
                "attempt finishes."
            )

        if new_execution_id == execution.id:
            raise ValueError("Recovery must use a new execution ID.")

        recovered_execution = self.create(
            execution_id=new_execution_id,
            initiated_by_principal_id=execution.initiated_by_principal_id,
            request=execution.request,
            created_at=created_at,
            recovered_from_execution_id=execution.id,
        )

        recovered_attempt = self._attempt_service.create_initial(
            execution_id=new_execution_id,
            attempt_id=new_attempt_id,
            created_at=created_at,
        )

        recovered_execution = self.attach_initial_attempt(
            recovered_execution,
            recovered_attempt,
        )

        return recovered_execution, recovered_attempt

    @staticmethod
    def _validate_current_attempt(
        execution: Execution,
        attempt: ExecutionAttempt,
    ) -> None:
        """Ensure an attempt belongs to and is current for an execution."""
        if attempt.execution_id != execution.id:
            raise ValueError("Attempt belongs to a different execution.")

        if execution.current_attempt_id != attempt.id:
            raise ValueError("Attempt is not the current attempt.")

    @staticmethod
    def _copy_execution(
        execution: Execution,
        status: ExecutionStatus,
        current_attempt_id: ExecutionAttemptId | None = None,
    ) -> Execution:
        """Create an updated immutable execution."""
        return Execution(
            id=execution.id,
            initiated_by_principal_id=execution.initiated_by_principal_id,
            request=execution.request,
            created_at=execution.created_at,
            status=status,
            current_attempt_id=(
                current_attempt_id
                if current_attempt_id is not None
                else execution.current_attempt_id
            ),
            recovered_from_execution_id=execution.recovered_from_execution_id,
        )
