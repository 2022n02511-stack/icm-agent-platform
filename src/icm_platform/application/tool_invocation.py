"""Runtime-independent contract and execution-scoped tool invocation."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from icm_platform.application.execution_lifecycle import (
    ExecutionLifecycleApplicationService,
)
from icm_platform.application.invocation_snapshot import (
    InvocationSnapshotApplicationService,
)
from icm_platform.application.tool_gateway import (
    ToolAuthorizationError,
    ToolGatewayApplicationService,
)
from icm_platform.domain.agents import AgentRevision
from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.executions.policy import ExecutionPolicy
from icm_platform.domain.primitives import (
    ApprovalRequestId,
    CorrelationId,
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    FrozenObject,
    PrincipalId,
    ToolInvocationId,
    utc_now,
)
from icm_platform.domain.runtimes import RuntimeEvent
from icm_platform.domain.tools import (
    AuthorizationOutcome,
    ToolApprovalRequest,
    ToolApprovalStatus,
    ToolInvocation,
    ToolInvocationReservation,
    ToolInvocationStatus,
)


@dataclass(frozen=True, slots=True)
class ToolApprovalPending:
    """Indicate that a tool invocation is awaiting human approval."""

    approval_request_id: ApprovalRequestId
    invocation_id: ToolInvocationId
    expires_at: datetime


ToolInvocationResult = FrozenObject | ToolApprovalPending

class ToolInvoker(Protocol):
    """Invoke tools through the platform authorization boundary."""

    def invoke(self, invocation: ToolInvocation) -> ToolInvocationResult:
        """Authorize and execute a tool invocation."""


class ToolInvokerFactory(Protocol):
    """Create tool invokers scoped to individual execution attempts."""

    def create(
        self,
        *,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        agent_revision: AgentRevision,
    ) -> ToolInvoker:
        """Create an invoker bound to the supplied execution context."""


class ExecutionScopedToolInvoker:
    """Bind tool invocation to one execution, attempt, and agent revision."""

    def __init__(
        self,
        *,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        agent_revision: AgentRevision,
        gateway: ToolGatewayApplicationService,
        lifecycle: ExecutionLifecycleApplicationService,
        event_id_factory: Callable[[], EventId],
        invocation_id_factory: Callable[[], ToolInvocationId],
        correlation_id_factory: Callable[[], CorrelationId],
        initiated_by_principal_id: PrincipalId | None = None,
        execution_policy: ExecutionPolicy | None = None,
        snapshot_service: InvocationSnapshotApplicationService | None = None,
        approval_request_id_factory: Callable[[], ApprovalRequestId] | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._execution_id = execution_id
        self._attempt_id = attempt_id
        self._agent_revision = agent_revision
        self._gateway = gateway
        self._lifecycle = lifecycle
        self._event_id_factory = event_id_factory
        self._invocation_id_factory = invocation_id_factory
        self._correlation_id_factory = correlation_id_factory
        self._initiated_by_principal_id = initiated_by_principal_id
        self._execution_policy = execution_policy
        self._snapshot_service = snapshot_service
        self._approval_request_id_factory = approval_request_id_factory
        self._clock = clock

    def invoke(self, invocation: ToolInvocation) -> ToolInvocationResult:
        """Reserve, authorize, execute, and resolve one scoped tool invocation."""
        if invocation.execution_id != self._execution_id:
            raise ValueError("Tool invocation belongs to a different execution.")

        authorization_result = self._gateway.evaluate(
            self._agent_revision,
            invocation,
        )
        decision = authorization_result.decision

        if decision.outcome == AuthorizationOutcome.DENY:
            raise ToolAuthorizationError(decision.reason)

        if decision.outcome == AuthorizationOutcome.APPROVAL_REQUIRED:
            if (
                self._initiated_by_principal_id is None
                or self._execution_policy is None
                or self._snapshot_service is None
                or self._approval_request_id_factory is None
            ):
                raise RuntimeError(
                    "Approval-required invocation dependencies are not configured."
                )

            created_at = self._clock()
            reservation = ToolInvocationReservation(
                id=self._invocation_id_factory(),
                execution_id=self._execution_id,
                attempt_id=self._attempt_id,
                correlation_id=self._correlation_id_factory(),
                status=ToolInvocationStatus.RESERVED,
            )

            expires_at = created_at + timedelta(
                seconds=self._execution_policy.approval_timeout_seconds
            )

            snapshot = self._snapshot_service.create(
                invocation,
                reservation.id,
                self._attempt_id,
                created_at,
            )

            approval_request = ToolApprovalRequest(
                id=self._approval_request_id_factory(),
                invocation_id=reservation.id,
                execution_id=self._execution_id,
                attempt_id=self._attempt_id,
                tool_id=invocation.tool_id,
                operation=invocation.operation,
                requested_by_principal_id=self._initiated_by_principal_id,
                status=ToolApprovalStatus.PENDING,
                created_at=created_at,
                expires_at=expires_at,
            )

            self._lifecycle.reserve_tool_invocation_for_approval(
                self._execution_id,
                self._attempt_id,
                invocation,
                reservation,
                snapshot,
                approval_request,
                self._event_id_factory(),
                self._event_id_factory(),
            )

            return ToolApprovalPending(
                approval_request_id=approval_request.id,
                invocation_id=reservation.id,
                expires_at=expires_at,
            )

        reservation = ToolInvocationReservation(
            id=self._invocation_id_factory(),
            execution_id=self._execution_id,
            attempt_id=self._attempt_id,
            correlation_id=self._correlation_id_factory(),
            status=ToolInvocationStatus.RESERVED,
        )

        payload = {
            "tool_id": str(invocation.tool_id),
            "operation": invocation.operation,
        }

        self._lifecycle.reserve_tool_invocation(
            self._execution_id,
            self._attempt_id,
            reservation,
            self._event_id_factory(),
            RuntimeEvent(
                event_type=ExecutionEventType.TOOL_CALL,
                timestamp=self._clock(),
                payload=FrozenObject(tuple(payload.items())),
            ),
        )

        try:
            result = self._gateway.invoke(self._agent_revision, invocation)
        except Exception as exc:
            try:
                self._lifecycle.resolve_tool_invocation(
                    self._execution_id,
                    self._attempt_id,
                    reservation.id,
                    ToolInvocationStatus.FAILED,
                    self._event_id_factory(),
                    RuntimeEvent(
                        event_type=ExecutionEventType.TOOL_RESULT,
                        timestamp=self._clock(),
                        payload=FrozenObject(
                            tuple(
                                {
                                    **payload,
                                    "status": "failed",
                                    "error_type": type(exc).__name__,
                                }.items()
                            )
                        ),
                    ),
                )
            except Exception as audit_error:
                exc.add_note(
                    "Resolving the failed tool invocation also failed: "
                    f"{type(audit_error).__name__}"
                )
            raise

        self._lifecycle.resolve_tool_invocation(
            self._execution_id,
            self._attempt_id,
            reservation.id,
            ToolInvocationStatus.SUCCEEDED,
            self._event_id_factory(),
            RuntimeEvent(
                event_type=ExecutionEventType.TOOL_RESULT,
                timestamp=self._clock(),
                payload=FrozenObject(tuple({**payload, "status": "succeeded"}.items())),
            ),
        )

        return result
