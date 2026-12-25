"""Application service for execution lifecycle operations."""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Protocol

from icm_platform.domain.event_services import ExecutionEventService
from icm_platform.domain.events import (
    ExecutionEvent,
    ExecutionEventDraft,
    ExecutionEventType,
)
from icm_platform.domain.execution_services import ExecutionLifecycleCoordinator
from icm_platform.domain.executions import (
    AttemptStatus,
    Execution,
    ExecutionAttempt,
    ExecutionRequest,
)
from icm_platform.domain.primitives import (
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    FrozenObject,
)


class ExecutionRepository(Protocol):
    """Persistence interface for executions."""

    def get(self, execution_id: ExecutionId) -> Execution | None:
        """Retrieve an execution by identity."""

    def save(self, execution: Execution) -> None:
        """Persist an execution."""


class ExecutionAttemptRepository(Protocol):
    """Persistence interface for execution attempts."""

    def list_by_execution(
        self,
        execution_id: ExecutionId,
    ) -> Sequence[ExecutionAttempt]:
        """Retrieve all attempts belonging to an execution."""

    def save(self, attempt: ExecutionAttempt) -> None:
        """Persist an execution attempt."""


class ExecutionEventRepository(Protocol):
    """Persistence interface for execution events."""

    def list_by_execution(
        self,
        execution_id: ExecutionId,
    ) -> Sequence[ExecutionEvent]:
        """Retrieve events belonging to an execution."""

    def save(self, event: ExecutionEvent) -> None:
        """Persist an execution event."""


class UnitOfWork(Protocol):
    """Transaction boundary for atomic application operations."""

    def __call__(self) -> AbstractContextManager[None]:
        """Return a transaction context manager."""


class ExecutionLifecycleApplicationService:
    """Coordinate lifecycle use cases with transactional persistence."""

    def __init__(
        self,
        execution_repository: ExecutionRepository,
        attempt_repository: ExecutionAttemptRepository,
        event_repository: ExecutionEventRepository,
        unit_of_work: UnitOfWork,
        coordinator: ExecutionLifecycleCoordinator | None = None,
        event_service: ExecutionEventService | None = None,
    ) -> None:
        self._executions = execution_repository
        self._attempts = attempt_repository
        self._events = event_repository
        self._unit_of_work = unit_of_work
        self._coordinator = coordinator or ExecutionLifecycleCoordinator()
        self._event_service = event_service or ExecutionEventService()

    def create(
        self,
        execution_id: ExecutionId,
        request: ExecutionRequest,
        created_at: datetime,
    ) -> Execution:
        """Create and persist a pending execution."""
        with self._unit_of_work():
            execution = self._coordinator.create(
                execution_id=execution_id,
                request=request,
                created_at=created_at,
            )
            self._executions.save(execution)
            return execution

    def attach_initial_attempt(
        self,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        created_at: datetime,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Create and persist an execution's initial attempt."""
        with self._unit_of_work():
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)
            self._coordinator.validate(execution, attempts)

            updated_execution, attempt = self._coordinator.attach_initial_attempt(
                execution, attempt_id, created_at
            )
            self._executions.save(updated_execution)
            self._attempts.save(attempt)
            return updated_execution, attempt

    def start(
        self,
        execution_id: ExecutionId,
        event_id: EventId,
        started_at: datetime,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Start the current attempt and persist its started event."""
        with self._unit_of_work():
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)

            self._validate_event_history(execution_id, attempts)

            updated_execution, updated_attempt = self._coordinator.start(
                execution,
                attempts,
                started_at,
            )

            draft = ExecutionEventDraft(
                id=event_id,
                execution_id=execution_id,
                attempt_id=updated_attempt.id,
                event_type=ExecutionEventType.ATTEMPT_STARTED,
                timestamp=started_at,
                payload=FrozenObject(()),
            )
            event = self._build_event(updated_attempt, draft)
            self._executions.save(updated_execution)
            self._attempts.save(updated_attempt)
            self._events.save(event)
            return updated_execution, updated_attempt

    def finish(
        self,
        execution_id: ExecutionId,
        status: AttemptStatus,
        event_id: EventId,
        finished_at: datetime,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Finish the current attempt and persist its terminal event."""
        with self._unit_of_work():
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)

            self._validate_event_history(execution_id, attempts)

            updated_execution, updated_attempt = self._coordinator.finish(
                execution,
                attempts,
                status,
                finished_at,
            )

            draft = ExecutionEventDraft(
                id=event_id,
                execution_id=execution_id,
                attempt_id=updated_attempt.id,
                event_type=self._terminal_event_type(status),
                timestamp=finished_at,
                payload=FrozenObject(()),
            )
            event = self._build_event(updated_attempt, draft)
            self._executions.save(updated_execution)
            self._attempts.save(updated_attempt)
            self._events.save(event)
            return updated_execution, updated_attempt

    def recover(
        self,
        execution_id: ExecutionId,
        interrupted_attempt_id: ExecutionAttemptId,
        new_attempt_id: ExecutionAttemptId,
        created_at: datetime,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Recover an interrupted execution with a new persisted attempt."""
        with self._unit_of_work():
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)
            self._validate_event_history(execution_id, attempts)

            updated_execution, recovered_attempt = self._coordinator.recover(
                execution,
                attempts,
                interrupted_attempt_id,
                new_attempt_id,
                created_at,
            )

            self._executions.save(updated_execution)
            self._attempts.save(recovered_attempt)

            updated_attempts = [*attempts, recovered_attempt]
            self._validate_event_history(execution_id, updated_attempts)

            return updated_execution, recovered_attempt

    def _get_execution(self, execution_id: ExecutionId) -> Execution:
        execution = self._executions.get(execution_id)
        if execution is None:
            raise ValueError(f"Execution not found: {execution_id}")
        return execution

    def _validate_event_history(
        self,
        execution_id: ExecutionId,
        attempts: Sequence[ExecutionAttempt],
    ) -> None:
        events = self._events.list_by_execution(execution_id)
        self._event_service.validate_history(events, attempts)

    def _build_event(
        self, attempt: ExecutionAttempt, draft: ExecutionEventDraft
    ) -> ExecutionEvent:
        existing_events = self._events.list_by_execution(attempt.execution_id)
        return self._event_service.append(existing_events, attempt, draft)

    @staticmethod
    def _terminal_event_type(status: AttemptStatus) -> ExecutionEventType:
        mapping = {
            AttemptStatus.SUCCEEDED: ExecutionEventType.ATTEMPT_SUCCEEDED,
            AttemptStatus.FAILED: ExecutionEventType.ATTEMPT_FAILED,
            AttemptStatus.CANCELLED: ExecutionEventType.ATTEMPT_CANCELLED,
            AttemptStatus.INTERRUPTED: ExecutionEventType.ATTEMPT_INTERRUPTED,
        }
        try:
            return mapping[status]
        except KeyError as exc:
            raise ValueError(
                f"Unsupported terminal attempt status: {status.value}"
            ) from exc
