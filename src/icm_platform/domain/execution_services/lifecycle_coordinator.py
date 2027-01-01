"""Coordinate execution lifecycle operations."""

from collections.abc import Sequence
from datetime import datetime

from icm_platform.domain.execution_services.attempts import (
    ExecutionAttemptService,
)
from icm_platform.domain.execution_services.executions import ExecutionService
from icm_platform.domain.execution_services.lifecycle_validation import (
    ExecutionLifecycleValidator,
)
from icm_platform.domain.execution_services.state_transitions import (
    ExecutionStateTransitionPolicy,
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
    ValidatedIdentifier,
)


class ExecutionLifecycleCoordinator:
    """Coordinate execution, attempt, and lifecycle validation services."""

    def __init__(
        self,
        execution_service: ExecutionService | None = None,
        attempt_service: ExecutionAttemptService | None = None,
        validator: ExecutionLifecycleValidator | None = None,
        transition_policy: ExecutionStateTransitionPolicy | None = None,
    ) -> None:
        self._attempt_service = attempt_service or ExecutionAttemptService()
        self._execution_service = execution_service or ExecutionService(
            attempt_service=self._attempt_service
        )
        self._validator = validator or ExecutionLifecycleValidator()
        self._transition_policy = transition_policy or ExecutionStateTransitionPolicy()

    def create(
        self,
        execution_id: ExecutionId,
        initiated_by_principal_id: ValidatedIdentifier[PrincipalId],
        request: ExecutionRequest,
        created_at: datetime,
    ) -> Execution:
        execution = self._execution_service.create(
            execution_id=execution_id,
            initiated_by_principal_id=initiated_by_principal_id,
            request=request,
            created_at=created_at,
        )
        self.validate(execution, [])
        return execution

    def attach_initial_attempt(
        self,
        execution: Execution,
        attempt_id: ExecutionAttemptId,
        created_at: datetime,
    ) -> tuple[Execution, ExecutionAttempt]:
        self.validate(execution, [])

        attempt = self._attempt_service.create_initial(
            execution_id=execution.id,
            attempt_id=attempt_id,
            created_at=created_at,
        )
        updated_execution = self._execution_service.attach_initial_attempt(
            execution,
            attempt,
        )

        self.validate(updated_execution, [attempt])
        return updated_execution, attempt

    def start(
        self,
        execution: Execution,
        attempts: Sequence[ExecutionAttempt],
        started_at: datetime,
    ) -> tuple[Execution, ExecutionAttempt]:
        self.validate(execution, attempts)
        attempt = self._current_attempt(execution, attempts)

        self._transition_policy.validate_execution_transition(
            execution.status,
            ExecutionStatus.RUNNING,
        )
        self._transition_policy.validate_attempt_transition(
            attempt.status,
            AttemptStatus.RUNNING,
        )

        updated_execution, updated_attempt = self._execution_service.start(
            execution,
            attempt,
            started_at,
        )

        updated_attempts = self._replace_attempt(
            attempts,
            updated_attempt,
        )
        self.validate(updated_execution, updated_attempts)
        return updated_execution, updated_attempt

    def suspend(
        self,
        execution: Execution,
        attempts: Sequence[ExecutionAttempt],
    ) -> tuple[Execution, ExecutionAttempt]:
        """Suspend the current execution and attempt."""
        self.validate(execution, attempts)
        attempt = self._current_attempt(execution, attempts)

        self._transition_policy.validate_execution_transition(
            execution.status,
            ExecutionStatus.SUSPENDED,
        )
        self._transition_policy.validate_attempt_transition(
            attempt.status,
            AttemptStatus.SUSPENDED,
        )

        updated_execution, updated_attempt = self._execution_service.suspend(
            execution,
            attempt,
        )

        updated_attempts = self._replace_attempt(attempts, updated_attempt)
        self.validate(updated_execution, updated_attempts)

        return updated_execution, updated_attempt

    def resume(
        self,
        execution: Execution,
        attempts: Sequence[ExecutionAttempt],
    ) -> tuple[Execution, ExecutionAttempt]:
        """Resume the current suspended execution and attempt."""
        self.validate(execution, attempts)
        attempt = self._current_attempt(execution, attempts)

        self._transition_policy.validate_execution_transition(
            execution.status,
            ExecutionStatus.RUNNING,
        )
        self._transition_policy.validate_attempt_transition(
            attempt.status,
            AttemptStatus.RUNNING,
        )

        updated_execution, updated_attempt = self._execution_service.resume(
            execution,
            attempt,
        )

        updated_attempts = self._replace_attempt(attempts, updated_attempt)
        self.validate(updated_execution, updated_attempts)

        return updated_execution, updated_attempt

    def finish(
        self,
        execution: Execution,
        attempts: Sequence[ExecutionAttempt],
        status: AttemptStatus,
        finished_at: datetime,
    ) -> tuple[Execution, ExecutionAttempt]:
        self.validate(execution, attempts)
        attempt = self._current_attempt(execution, attempts)

        target_execution_status = self._execution_status_for_attempt(status)

        self._transition_policy.validate_execution_transition(
            execution.status,
            target_execution_status,
        )
        self._transition_policy.validate_attempt_transition(
            attempt.status,
            status,
        )

        updated_execution, updated_attempt = self._execution_service.finish(
            execution,
            attempt,
            status,
            finished_at,
        )

        updated_attempts = self._replace_attempt(
            attempts,
            updated_attempt,
        )
        self.validate(updated_execution, updated_attempts)
        return updated_execution, updated_attempt

    def recover(
        self,
        execution: Execution,
        attempts: Sequence[ExecutionAttempt],
        interrupted_attempt_id: ExecutionAttemptId,
        new_execution_id: ExecutionId,
        new_attempt_id: ExecutionAttemptId,
        created_at: datetime,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Create a new execution linked to an interrupted execution."""
        self.validate(execution, attempts)

        recovered_execution, recovered_attempt = self._execution_service.recover(
            execution,
            attempts,
            interrupted_attempt_id,
            new_execution_id,
            new_attempt_id,
            created_at,
        )

        self.validate(recovered_execution, [recovered_attempt])
        return recovered_execution, recovered_attempt

    def validate(
        self,
        execution: Execution,
        attempts: Sequence[ExecutionAttempt],
    ) -> None:
        """Validate an execution against its complete attempt history."""
        self._validator.validate(execution, attempts)

    @staticmethod
    def _current_attempt(
        execution: Execution,
        attempts: Sequence[ExecutionAttempt],
    ) -> ExecutionAttempt:
        if execution.current_attempt_id is None:
            raise ValueError("Execution has no current attempt.")

        for attempt in attempts:
            if attempt.id == execution.current_attempt_id:
                return attempt

        raise ValueError("Current attempt is missing from attempt history.")

    @staticmethod
    def _replace_attempt(
        attempts: Sequence[ExecutionAttempt],
        updated_attempt: ExecutionAttempt,
    ) -> list[ExecutionAttempt]:
        return [
            updated_attempt if attempt.id == updated_attempt.id else attempt
            for attempt in attempts
        ]

    @staticmethod
    def _execution_status_for_attempt(
        status: AttemptStatus,
    ) -> ExecutionStatus:
        try:
            return ExecutionStatus(status.value)
        except ValueError as exc:
            raise ValueError(
                f"Unsupported terminal attempt status: {status.value}"
            ) from exc
