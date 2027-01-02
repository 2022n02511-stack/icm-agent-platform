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
    ExecutionStatus,
)
from icm_platform.domain.primitives import (
    ApprovalRequestId,
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    FrozenObject,
    PrincipalId,
    ToolInvocationId,
    ValidatedIdentifier,
)
from icm_platform.domain.runtimes import RuntimeEvent
from icm_platform.domain.tools import (
    ToolApprovalRequest,
    ToolApprovalStatus,
    ToolInvocation,
    ToolInvocationReconciliation,
    ToolInvocationReservation,
    ToolInvocationSnapshot,
    ToolInvocationStatus,
)

_RUNTIME_ACTIVITY_EVENT_TYPES = frozenset(
    {
        ExecutionEventType.OUTPUT,
        ExecutionEventType.TOOL_CALL,
        ExecutionEventType.TOOL_RESULT,
        ExecutionEventType.CHECKPOINT_CREATED,
        ExecutionEventType.ARTIFACT_CREATED,
    }
)


class ToolInvocationSnapshotRepository(Protocol):
    """Persistence interface for encrypted invocation snapshot metadata."""

    def get(
        self,
        invocation_id: ToolInvocationId,
    ) -> ToolInvocationSnapshot | None:
        """Retrieve snapshot metadata for an invocation."""

    def create(self, snapshot: ToolInvocationSnapshot) -> None:
        """Persist immutable snapshot metadata."""


class ToolApprovalRequestRepository(Protocol):
    """Persistence interface for tool approval requests."""

    def get(
        self,
        request_id: ApprovalRequestId,
    ) -> ToolApprovalRequest | None:
        """Retrieve an approval request by its identifier."""

    def get_by_invocation(
        self,
        invocation_id: ToolInvocationId,
    ) -> ToolApprovalRequest | None:
        """Retrieve approval request for an invocation."""

    def create(self, request: ToolApprovalRequest) -> None:
        """Persist a pending approval request."""

    def resolve(self, request: ToolApprovalRequest) -> None:
        """Persist a terminal transition from pending."""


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


class ToolInvocationReservationRepository(Protocol):
    """Persistence interface for tool invocation reservations."""

    def get(
        self,
        reservation_id: ToolInvocationId,
    ) -> ToolInvocationReservation | None:
        """Retrieve a reservation by identity."""

    def list_unresolved_by_attempt(
        self,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
    ) -> list[ToolInvocationReservation]:
        """Retrieve unresolved reservations for an attempt."""

    def create(self, reservation: ToolInvocationReservation) -> None:
        """Persist a new reservation."""

    def resolve(
        self,
        reservation_id: ToolInvocationId,
        status: ToolInvocationStatus,
    ) -> None:
        """Transition a reservation to a terminal status."""


class ToolInvocationReconciliationRepository(Protocol):
    """Persistence interface for tool invocation reconciliations."""

    def get(
        self,
        reservation_id: ToolInvocationId,
    ) -> ToolInvocationReconciliation | None:
        """Retrieve a reconciliation by reservation identity."""

    def create(self, reconciliation: ToolInvocationReconciliation) -> None:
        """Persist an immutable reconciliation record."""


class UnitOfWork(Protocol):
    """Transaction boundary for atomic application operations."""

    def __call__(
        self,
        *,
        write: bool = False,
    ) -> AbstractContextManager[None]: ...


class ExecutionLifecycleApplicationService:
    """Coordinate lifecycle use cases with transactional persistence."""

    def __init__(
        self,
        execution_repository: ExecutionRepository,
        attempt_repository: ExecutionAttemptRepository,
        event_repository: ExecutionEventRepository,
        unit_of_work: UnitOfWork,
        tool_invocation_reservation_repository: ToolInvocationReservationRepository,
        tool_invocation_reconciliation_repository: (
            ToolInvocationReconciliationRepository
        ),
        tool_invocation_snapshot_repository: ToolInvocationSnapshotRepository,
        tool_approval_request_repository: ToolApprovalRequestRepository,
        coordinator: ExecutionLifecycleCoordinator | None = None,
        event_service: ExecutionEventService | None = None,
    ) -> None:
        self._executions = execution_repository
        self._attempts = attempt_repository
        self._events = event_repository
        self._unit_of_work = unit_of_work
        self._coordinator = coordinator or ExecutionLifecycleCoordinator()
        self._event_service = event_service or ExecutionEventService()
        self._tool_invocation_reservations = tool_invocation_reservation_repository
        self._tool_invocation_reconciliations = (
            tool_invocation_reconciliation_repository
        )
        self._tool_invocation_snapshots = tool_invocation_snapshot_repository
        self._tool_approval_requests = tool_approval_request_repository

    def get_execution(self, execution_id: ExecutionId) -> Execution:
        """Retrieve an execution by its stable identifier."""
        with self._unit_of_work():
            return self._get_execution(execution_id)

    def validate_recovery(
        self,
        execution_id: ExecutionId,
        interrupted_attempt_id: ExecutionAttemptId,
        new_execution_id: ExecutionId,
        new_attempt_id: ExecutionAttemptId,
        created_at: datetime,
    ) -> None:
        """Validate recovery eligibility without persisting a new attempt."""
        with self._unit_of_work():
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)
            self._validate_event_history(execution_id, attempts)

            self._coordinator.recover(
                execution,
                attempts,
                interrupted_attempt_id,
                new_execution_id,
                new_attempt_id,
                created_at,
            )

    def create(
        self,
        execution_id: ExecutionId,
        initiated_by_principal_id: ValidatedIdentifier[PrincipalId],
        request: ExecutionRequest,
        created_at: datetime,
    ) -> Execution:
        """Create and persist a pending execution."""
        with self._unit_of_work(write=True):
            execution = self._coordinator.create(
                execution_id=execution_id,
                initiated_by_principal_id=initiated_by_principal_id,
                request=request,
                created_at=created_at,
            )
            self._executions.save(execution)
            return execution

    def create_and_start(
        self,
        execution_id: ExecutionId,
        initiated_by_principal_id: ValidatedIdentifier[PrincipalId],
        request: ExecutionRequest,
        attempt_id: ExecutionAttemptId,
        started_event_id: EventId,
        created_at: datetime,
        started_at: datetime,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Create an execution and start its initial attempt atomically."""
        with self._unit_of_work(write=True):
            execution = self._coordinator.create(
                execution_id=execution_id,
                initiated_by_principal_id=initiated_by_principal_id,
                request=request,
                created_at=created_at,
            )
            self._executions.save(execution)

            attempts = self._attempts.list_by_execution(execution_id)
            self._coordinator.validate(execution, attempts)

            updated_execution, attempt = self._coordinator.attach_initial_attempt(
                execution,
                attempt_id,
                created_at,
            )

            self._attempts.save(attempt)
            self._executions.save(updated_execution)

            updated_attempts = [*attempts, attempt]
            self._validate_event_history(execution_id, updated_attempts)

            return self._start_attempt(
                updated_execution,
                updated_attempts,
                started_event_id,
                started_at,
            )

    def attach_initial_attempt(
        self,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        created_at: datetime,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Create and persist an execution's initial attempt."""
        with self._unit_of_work(write=True):
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)
            self._coordinator.validate(execution, attempts)

            updated_execution, attempt = self._coordinator.attach_initial_attempt(
                execution, attempt_id, created_at
            )
            self._attempts.save(attempt)
            self._executions.save(updated_execution)
            return updated_execution, attempt

    def _start_attempt(
        self,
        execution: Execution,
        attempts: Sequence[ExecutionAttempt],
        event_id: EventId,
        started_at: datetime,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Start an attempt and persist its lifecycle event."""
        updated_execution, updated_attempt = self._coordinator.start(
            execution,
            attempts,
            started_at,
        )

        draft = ExecutionEventDraft(
            id=event_id,
            execution_id=updated_execution.id,
            attempt_id=updated_attempt.id,
            event_type=ExecutionEventType.ATTEMPT_STARTED,
            timestamp=started_at,
            payload=FrozenObject(()),
        )
        event = self._build_event(updated_attempt, draft)

        self._attempts.save(updated_attempt)
        self._executions.save(updated_execution)
        self._events.save(event)

        return updated_execution, updated_attempt

    def start(
        self,
        execution_id: ExecutionId,
        event_id: EventId,
        started_at: datetime,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Start the current attempt and persist its started event."""
        with self._unit_of_work(write=True):
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)

            self._validate_event_history(execution_id, attempts)

            return self._start_attempt(
                execution,
                attempts,
                event_id,
                started_at,
            )

    def suspend(
        self,
        execution_id: ExecutionId,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Atomically suspend the current execution and attempt."""
        with self._unit_of_work(write=True):
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)

            self._validate_event_history(execution_id, attempts)

            updated_execution, updated_attempt = self._coordinator.suspend(
                execution,
                attempts,
            )

            self._executions.save(updated_execution)
            self._attempts.save(updated_attempt)

            return updated_execution, updated_attempt

    def resume(
        self,
        execution_id: ExecutionId,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Atomically resume the existing suspended attempt."""
        with self._unit_of_work(write=True):
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)

            self._validate_event_history(execution_id, attempts)

            updated_execution, updated_attempt = self._coordinator.resume(
                execution,
                attempts,
            )

            self._executions.save(updated_execution)
            self._attempts.save(updated_attempt)

            return updated_execution, updated_attempt

    def finish(
        self,
        execution_id: ExecutionId,
        status: AttemptStatus,
        event_id: EventId,
        finished_at: datetime,
        payload: FrozenObject | None = None,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Finish the current attempt and persist its terminal event."""
        with self._unit_of_work(write=True):
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)

            self._validate_event_history(execution_id, attempts)

            if execution.current_attempt_id is not None:
                unresolved = (
                    self._tool_invocation_reservations.list_unresolved_by_attempt(
                        execution_id,
                        execution.current_attempt_id,
                    )
                )
                if unresolved and status != AttemptStatus.INTERRUPTED:
                    raise ValueError(
                        "Cannot finish execution while tool invocations"
                        " remain unresolved."
                    )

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
                payload=payload if payload is not None else FrozenObject(()),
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
        new_execution_id: ExecutionId,
        new_attempt_id: ExecutionAttemptId,
        created_at: datetime,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Recover an interrupted execution with a new persisted attempt."""
        with self._unit_of_work(write=True):
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)
            self._validate_event_history(execution_id, attempts)

            unresolved = self._tool_invocation_reservations.list_unresolved_by_attempt(
                execution_id,
                interrupted_attempt_id,
            )
            if unresolved:
                raise ValueError(
                    "Cannot recover execution while tool invocations remain unresolved."
                )

            if self._executions.get(new_execution_id) is not None:
                raise ValueError("Recovery execution ID already exists.")

            recovered_execution, recovered_attempt = self._coordinator.recover(
                execution,
                attempts,
                interrupted_attempt_id,
                new_execution_id,
                new_attempt_id,
                created_at,
            )

            pending_execution = recovered_execution.model_copy(
                update={"current_attempt_id": None}
            )
            self._executions.save(pending_execution)
            self._attempts.save(recovered_attempt)
            self._executions.save(recovered_execution)

            self._validate_event_history(new_execution_id, [recovered_attempt])

            return recovered_execution, recovered_attempt

    def recover_and_start(
        self,
        execution_id: ExecutionId,
        interrupted_attempt_id: ExecutionAttemptId,
        new_execution_id: ExecutionId,
        new_attempt_id: ExecutionAttemptId,
        started_event_id: EventId,
        created_at: datetime,
        started_at: datetime,
    ) -> tuple[Execution, ExecutionAttempt]:
        """Recover an interrupted execution and start its new attempt atomically."""
        with self._unit_of_work(write=True):
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)

            self._validate_event_history(execution_id, attempts)

            unresolved = self._tool_invocation_reservations.list_unresolved_by_attempt(
                execution_id,
                interrupted_attempt_id,
            )
            if unresolved:
                raise ValueError(
                    "Cannot recover execution while tool invocations remain unresolved."
                )

            if self._executions.get(new_execution_id) is not None:
                raise ValueError("Recovery execution ID already exists.")

            recovered_execution, recovered_attempt = self._coordinator.recover(
                execution,
                attempts,
                interrupted_attempt_id,
                new_execution_id,
                new_attempt_id,
                created_at,
            )

            # Insert the new execution before its attempt to satisfy the execution FK.
            pending_execution = recovered_execution.model_copy(
                update={"current_attempt_id": None}
            )
            self._executions.save(pending_execution)
            self._attempts.save(recovered_attempt)
            self._executions.save(recovered_execution)

            self._validate_event_history(new_execution_id, [recovered_attempt])

            return self._start_attempt(
                recovered_execution,
                [recovered_attempt],
                started_event_id,
                started_at,
            )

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

    def reserve_tool_invocation(
        self,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        reservation: ToolInvocationReservation,
        event_id: EventId,
        runtime_event: RuntimeEvent,
    ) -> ExecutionEvent:
        """Atomically reserve a tool invocation and record its call event."""
        if reservation.status != ToolInvocationStatus.RESERVED:
            raise ValueError("Tool invocation must have reserved status.")

        if (
            reservation.execution_id != execution_id
            or reservation.attempt_id != attempt_id
        ):
            raise ValueError("Tool invocation reservation scope does not match.")

        if runtime_event.event_type != ExecutionEventType.TOOL_CALL:
            raise ValueError("Tool reservation requires a tool-call event.")

        with self._unit_of_work(write=True):
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)

            self._validate_event_history(execution_id, attempts)

            if execution.status != ExecutionStatus.RUNNING:
                raise ValueError("Cannot reserve tools for a non-running execution.")

            if execution.current_attempt_id != attempt_id:
                raise ValueError(
                    "Tool invocation does not belong to the current attempt."
                )

            attempt = next((item for item in attempts if item.id == attempt_id), None)

            if attempt is None or attempt.status != AttemptStatus.RUNNING:
                raise ValueError("Cannot reserve tools for a non-running attempt.")

            self._tool_invocation_reservations.create(reservation)

            draft = ExecutionEventDraft(
                id=event_id,
                execution_id=execution_id,
                attempt_id=attempt_id,
                correlation_id=reservation.correlation_id,
                event_type=ExecutionEventType.TOOL_CALL,
                timestamp=runtime_event.timestamp,
                payload=runtime_event.payload,
            )
            event = self._build_event(attempt, draft)
            self._events.save(event)

            return event

    def reserve_tool_invocation_for_approval(
        self,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        invocation: ToolInvocation,
        reservation: ToolInvocationReservation,
        snapshot: ToolInvocationSnapshot,
        approval_request: ToolApprovalRequest,
        tool_call_event_id: EventId,
        approval_event_id: EventId,
    ) -> tuple[ExecutionEvent, ExecutionEvent]:
        """Atomically reserve an invocation and request human approval."""
        if reservation.status != ToolInvocationStatus.RESERVED:
            raise ValueError("Tool invocation must have reserved status.")

        if (
            invocation.execution_id != execution_id
            or reservation.execution_id != execution_id
            or reservation.attempt_id != attempt_id
        ):
            raise ValueError("Tool invocation reservation scope does not match.")

        if (
            snapshot.invocation_id != reservation.id
            or snapshot.execution_id != execution_id
            or snapshot.attempt_id != attempt_id
        ):
            raise ValueError("Invocation snapshot scope does not match.")

        if (
            approval_request.invocation_id != reservation.id
            or approval_request.execution_id != execution_id
            or approval_request.attempt_id != attempt_id
            or approval_request.tool_id != invocation.tool_id
            or approval_request.operation != invocation.operation
        ):
            raise ValueError("Approval request scope does not match.")

        if approval_request.status != ToolApprovalStatus.PENDING:
            raise ValueError("New approval requests must be pending.")

        with self._unit_of_work(write=True):
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)

            self._validate_event_history(execution_id, attempts)

            if execution.status != ExecutionStatus.RUNNING:
                raise ValueError("Cannot request approval for a non-running execution.")

            if execution.current_attempt_id != attempt_id:
                raise ValueError(
                    "Tool invocation does not belong to the current attempt."
                )

            if approval_request.requested_by_principal_id != (
                execution.initiated_by_principal_id
            ):
                raise ValueError("Approval requester must be the execution initiator.")

            attempt = next((item for item in attempts if item.id == attempt_id), None)

            if attempt is None or attempt.status != AttemptStatus.RUNNING:
                raise ValueError("Cannot request approval for a non-running attempt.")

            if self._tool_invocation_snapshots.get(reservation.id) is not None:
                raise ValueError("Invocation snapshot already exists.")

            if (
                self._tool_approval_requests.get_by_invocation(reservation.id)
                is not None
            ):
                raise ValueError("Approval request already exists.")

            self._tool_invocation_reservations.create(reservation)
            self._tool_invocation_snapshots.create(snapshot)
            self._tool_approval_requests.create(approval_request)

            tool_call = self._build_event(
                attempt,
                ExecutionEventDraft(
                    id=tool_call_event_id,
                    execution_id=execution_id,
                    attempt_id=attempt_id,
                    correlation_id=reservation.correlation_id,
                    event_type=ExecutionEventType.TOOL_CALL,
                    timestamp=approval_request.created_at,
                    payload=FrozenObject(
                        (
                            ("tool_id", str(invocation.tool_id)),
                            ("operation", invocation.operation),
                            ("approval_required", True),
                        )
                    ),
                ),
            )
            self._events.save(tool_call)

            approval_event = self._build_event(
                attempt,
                ExecutionEventDraft(
                    id=approval_event_id,
                    execution_id=execution_id,
                    attempt_id=attempt_id,
                    correlation_id=reservation.correlation_id,
                    event_type=ExecutionEventType.HUMAN_APPROVAL_REQUESTED,
                    timestamp=approval_request.created_at,
                    payload=FrozenObject(
                        (
                            ("approval_request_id", str(approval_request.id)),
                            ("invocation_id", str(reservation.id)),
                            ("tool_id", str(invocation.tool_id)),
                            ("operation", invocation.operation),
                        )
                    ),
                ),
            )
            self._events.save(approval_event)

            return tool_call, approval_event

    def _resolve_tool_approval_in_transaction(
        self,
        request_id: ApprovalRequestId,
        decision: ToolApprovalStatus,
        resolver_principal_id: PrincipalId,
        resolved_at: datetime,
        event_id: EventId,
    ) -> ExecutionEvent:
        """Resolve an approval through an authorized human decision."""
        if decision not in {
            ToolApprovalStatus.APPROVED,
            ToolApprovalStatus.REJECTED,
        }:
            raise ValueError("Human approval decision must be approved or rejected.")

        return self._transition_tool_approval_in_transaction(
            request_id=request_id,
            decision=decision,
            resolved_at=resolved_at,
            event_id=event_id,
            actor_principal_id=resolver_principal_id,
        )

    def _expire_tool_approval_in_transaction(
        self,
        request_id: ApprovalRequestId,
        expired_at: datetime,
        event_id: EventId,
    ) -> ExecutionEvent:
        """Expire an approval after its deadline."""
        return self._transition_tool_approval_in_transaction(
            request_id=request_id,
            decision=ToolApprovalStatus.EXPIRED,
            resolved_at=expired_at,
            event_id=event_id,
        )

    def _cancel_tool_approval_in_transaction(
        self,
        request_id: ApprovalRequestId,
        cancelled_by_principal_id: PrincipalId,
        cancelled_at: datetime,
        event_id: EventId,
    ) -> ExecutionEvent:
        """Cancel an approval at the request of its execution initiator."""
        return self._transition_tool_approval_in_transaction(
            request_id=request_id,
            decision=ToolApprovalStatus.CANCELLED,
            resolved_at=cancelled_at,
            event_id=event_id,
            actor_principal_id=cancelled_by_principal_id,
        )

    def _transition_tool_approval_in_transaction(
        self,
        *,
        request_id: ApprovalRequestId,
        decision: ToolApprovalStatus,
        resolved_at: datetime,
        event_id: EventId,
        actor_principal_id: PrincipalId | None = None,
    ) -> ExecutionEvent:
        """Persist a terminal approval transition and its audit event."""
        if decision not in {
            ToolApprovalStatus.APPROVED,
            ToolApprovalStatus.REJECTED,
            ToolApprovalStatus.EXPIRED,
            ToolApprovalStatus.CANCELLED,
        }:
            raise ValueError("Unsupported approval transition.")

        current = self._tool_approval_requests.get(request_id)
        if current is None:
            raise ValueError("Approval request was not found.")

        if current.status != ToolApprovalStatus.PENDING:
            raise ValueError("Approval request is already resolved.")

        reservation = self._tool_invocation_reservations.get(current.invocation_id)
        if (
            reservation is None
            or reservation.execution_id != current.execution_id
            or reservation.attempt_id != current.attempt_id
            or reservation.status != ToolInvocationStatus.RESERVED
        ):
            raise ValueError("Approval invocation reservation is not pending.")

        execution = self._get_execution(current.execution_id)
        attempts = self._attempts.list_by_execution(current.execution_id)
        self._validate_event_history(current.execution_id, attempts)

        if execution.status != ExecutionStatus.RUNNING:
            raise ValueError("Cannot resolve approvals for a non-running execution.")

        if execution.current_attempt_id != current.attempt_id:
            raise ValueError("Approval request does not belong to the current attempt.")

        attempt = next(
            (item for item in attempts if item.id == current.attempt_id),
            None,
        )
        if attempt is None or attempt.status != AttemptStatus.RUNNING:
            raise ValueError("Cannot resolve approvals for a non-running attempt.")

        if decision == ToolApprovalStatus.APPROVED:
            if actor_principal_id is None:
                raise ValueError("Approval requires a human resolver.")
            resolved = current.approve(actor_principal_id, resolved_at)
        elif decision == ToolApprovalStatus.REJECTED:
            if actor_principal_id is None:
                raise ValueError("Rejection requires a human resolver.")
            resolved = current.reject(actor_principal_id, resolved_at)
        elif decision == ToolApprovalStatus.EXPIRED:
            if actor_principal_id is not None:
                raise ValueError("Expiry cannot have a human resolver.")
            resolved = current.expire(resolved_at)
        else:
            if actor_principal_id is None:
                raise ValueError("Cancellation requires the execution initiator.")
            if (
                actor_principal_id != execution.initiated_by_principal_id
                or actor_principal_id != current.requested_by_principal_id
            ):
                raise PermissionError(
                    "Only the execution initiator may cancel this approval."
                )
            resolved = current.cancel(resolved_at)

        payload = [
            ("approval_request_id", str(current.id)),
            ("invocation_id", str(current.invocation_id)),
            ("status", resolved.status.value),
        ]

        if decision in {
            ToolApprovalStatus.APPROVED,
            ToolApprovalStatus.REJECTED,
        }:
            payload.append(("resolved_by_principal_id", str(actor_principal_id)))
        elif decision == ToolApprovalStatus.EXPIRED:
            payload.append(("resolution_source", "expiry"))
        else:
            payload.extend(
                (
                    ("resolution_source", "cancellation"),
                    ("cancelled_by_principal_id", str(actor_principal_id)),
                )
            )

        draft = ExecutionEventDraft(
            id=event_id,
            execution_id=current.execution_id,
            attempt_id=current.attempt_id,
            correlation_id=reservation.correlation_id,
            event_type=ExecutionEventType.HUMAN_APPROVAL_RESOLVED,
            timestamp=resolved_at,
            payload=FrozenObject(tuple(payload)),
        )

        event = self._build_event(attempt, draft)
        self._tool_approval_requests.resolve(resolved)
        self._events.save(event)
        return event

    def resolve_tool_invocation(
        self,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        reservation_id: ToolInvocationId,
        status: ToolInvocationStatus,
        event_id: EventId,
        runtime_event: RuntimeEvent,
    ) -> ExecutionEvent:
        """Resolve a tool reservation and persist its result atomically."""
        if status == ToolInvocationStatus.RESERVED:
            raise ValueError("Tool invocation must have a terminal status.")

        if runtime_event.event_type != ExecutionEventType.TOOL_RESULT:
            raise ValueError("Tool resolution requires a tool-result event.")

        with self._unit_of_work(write=True):
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)

            self._validate_event_history(execution_id, attempts)

            if execution.status != ExecutionStatus.RUNNING:
                raise ValueError("Cannot resolve tools for a non-running execution.")

            if execution.current_attempt_id != attempt_id:
                raise ValueError(
                    "Tool invocation does not belong to the current attempt."
                )

            attempt = next((item for item in attempts if item.id == attempt_id), None)

            if attempt is None or attempt.status != AttemptStatus.RUNNING:
                raise ValueError("Cannot resolve tools for a non-running attempt.")

            reservation = self._tool_invocation_reservations.get(reservation_id)

            if reservation is None:
                raise ValueError("Tool invocation reservation was not found.")

            if (
                reservation.execution_id != execution_id
                or reservation.attempt_id != attempt_id
            ):
                raise ValueError("Tool invocation reservation scope does not match.")

            if reservation.status != ToolInvocationStatus.RESERVED:
                raise ValueError("Tool invocation reservation is already resolved.")

            self._tool_invocation_reservations.resolve(reservation_id, status)

            draft = ExecutionEventDraft(
                id=event_id,
                execution_id=execution_id,
                attempt_id=attempt_id,
                correlation_id=reservation.correlation_id,
                event_type=ExecutionEventType.TOOL_RESULT,
                timestamp=runtime_event.timestamp,
                payload=runtime_event.payload,
            )
            event = self._build_event(attempt, draft)
            self._events.save(event)

            return event

    def reconcile_tool_invocation(
        self,
        reservation_id: ToolInvocationId,
        status: ToolInvocationStatus,
        reconciled_at: datetime,
    ) -> ToolInvocationReconciliation:
        """Reconcile an unresolved invocation using its externally confirmed outcome."""
        if status == ToolInvocationStatus.RESERVED:
            raise ValueError("Reconciliation requires a terminal status.")

        with self._unit_of_work(write=True):
            reservation = self._tool_invocation_reservations.get(reservation_id)

            if reservation is None:
                raise ValueError("Tool invocation reservation was not found.")

            if reservation.status != ToolInvocationStatus.RESERVED:
                raise ValueError("Tool invocation reservation is already resolved.")

            execution = self._get_execution(reservation.execution_id)
            attempts = self._attempts.list_by_execution(reservation.execution_id)

            self._validate_event_history(reservation.execution_id, attempts)

            if execution.status != ExecutionStatus.INTERRUPTED:
                raise ValueError(
                    "Can only reconcile tool invocations for interrupted executions."
                )

            if execution.current_attempt_id != reservation.attempt_id:
                raise ValueError(
                    "Tool invocation does not belong to the interrupted attempt."
                )

            attempt = next(
                (item for item in attempts if item.id == reservation.attempt_id),
                None,
            )

            if attempt is None or attempt.status != AttemptStatus.INTERRUPTED:
                raise ValueError("Tool invocation attempt is not interrupted.")

            existing = self._tool_invocation_reconciliations.get(reservation_id)

            if existing is not None:
                raise ValueError("Tool invocation is already reconciled.")

            reconciliation = ToolInvocationReconciliation(
                reservation_id=reservation_id,
                status=status,
                reconciled_at=reconciled_at,
            )

            self._tool_invocation_reservations.resolve(reservation_id, status)
            self._tool_invocation_reconciliations.create(reconciliation)

            return reconciliation

    def record_runtime_event(
        self,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        event_id: EventId,
        runtime_event: RuntimeEvent,
    ) -> ExecutionEvent:
        """Persist one activity event from the current running attempt."""
        if runtime_event.event_type not in _RUNTIME_ACTIVITY_EVENT_TYPES:
            raise ValueError(
                f"Runtime cannot emit lifecycle event: {runtime_event.event_type.value}"
            )

        with self._unit_of_work(write=True):
            execution = self._get_execution(execution_id)
            attempts = self._attempts.list_by_execution(execution_id)

            self._validate_event_history(execution_id, attempts)

            if execution.status != ExecutionStatus.RUNNING:
                raise ValueError("Cannot record events for a non-running execution.")

            if execution.current_attempt_id != attempt_id:
                raise ValueError(
                    "Runtime event does not belong to the current attempt."
                )

            attempt = next(
                (item for item in attempts if item.id == attempt_id),
                None,
            )
            if attempt is None:
                raise ValueError("Current execution attempt was not found.")

            if attempt.status != AttemptStatus.RUNNING:
                raise ValueError("Cannot record events for a non-running attempt.")

            draft = ExecutionEventDraft(
                id=event_id,
                execution_id=execution_id,
                attempt_id=attempt_id,
                event_type=runtime_event.event_type,
                timestamp=runtime_event.timestamp,
                payload=runtime_event.payload,
            )
            event = self._build_event(attempt, draft)
            self._events.save(event)
            return event
