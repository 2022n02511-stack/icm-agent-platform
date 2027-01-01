"""Runtime-independent contract and execution-scoped tool invocation."""

from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from icm_platform.application.execution_lifecycle import (
    ExecutionLifecycleApplicationService,
)
from icm_platform.application.tool_gateway import (
    ToolAuthorizationError,
    ToolGatewayApplicationService,
)
from icm_platform.domain.agents import AgentRevision
from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.primitives import (
    CorrelationId,
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    FrozenObject,
    ToolInvocationId,
    utc_now,
)
from icm_platform.domain.runtimes import RuntimeEvent
from icm_platform.domain.tools import (
    AuthorizationOutcome,
    ToolInvocation,
    ToolInvocationReservation,
    ToolInvocationStatus,
)


class ToolInvoker(Protocol):
    """Invoke tools through the platform authorization boundary."""

    def invoke(self, invocation: ToolInvocation) -> FrozenObject:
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
        self._clock = clock

    def invoke(self, invocation: ToolInvocation) -> FrozenObject:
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
