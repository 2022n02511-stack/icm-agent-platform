"""Runtime-independent contract and execution-scoped tool invocation."""

from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from icm_platform.application.execution_lifecycle import (
    ExecutionLifecycleApplicationService,
)
from icm_platform.application.tool_gateway import ToolGatewayApplicationService
from icm_platform.domain.agents import AgentRevision
from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.primitives import (
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    FrozenObject,
    utc_now,
)
from icm_platform.domain.runtimes import RuntimeEvent
from icm_platform.domain.tools import ToolInvocation


class ToolInvoker(Protocol):
    """Invoke tools through the platform authorization boundary."""

    def invoke(self, invocation: ToolInvocation) -> FrozenObject:
        """Authorize and execute a tool invocation."""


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
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._execution_id = execution_id
        self._attempt_id = attempt_id
        self._agent_revision = agent_revision
        self._gateway = gateway
        self._lifecycle = lifecycle
        self._event_id_factory = event_id_factory
        self._clock = clock

    def invoke(self, invocation: ToolInvocation) -> FrozenObject:
        """Record, authorize, and execute one scoped tool invocation."""
        if invocation.execution_id != self._execution_id:
            raise ValueError("Tool invocation belongs to a different execution.")

        self._record_event(
            ExecutionEventType.TOOL_CALL,
            invocation,
            {"tool_id": str(invocation.tool_id), "operation": invocation.operation},
        )

        try:
            result = self._gateway.invoke(self._agent_revision, invocation)
        except Exception as exc:
            try:
                self._record_event(
                    ExecutionEventType.TOOL_RESULT,
                    invocation,
                    {
                        "tool_id": str(invocation.tool_id),
                        "operation": invocation.operation,
                        "status": "failed",
                        "error_type": type(exc).__name__,
                    },
                )
            except Exception as audit_error:
                exc.add_note(
                    "Recording the failed tool result also failed: "
                    f"{type(audit_error).__name__}"
                )
            raise

        self._record_event(
            ExecutionEventType.TOOL_RESULT,
            invocation,
            {
                "tool_id": str(invocation.tool_id),
                "operation": invocation.operation,
                "status": "succeeded",
            },
        )
        return result

    def _record_event(
        self,
        event_type: ExecutionEventType,
        invocation: ToolInvocation,
        payload: dict[str, str],
    ) -> None:
        """Persist a sanitized tool activity event."""
        self._lifecycle.record_runtime_event(
            self._execution_id,
            self._attempt_id,
            self._event_id_factory(),
            RuntimeEvent(
                event_type=event_type,
                timestamp=self._clock(),
                payload=FrozenObject(
                    tuple((key, value) for key, value in payload.items())
                ),
            ),
        )
