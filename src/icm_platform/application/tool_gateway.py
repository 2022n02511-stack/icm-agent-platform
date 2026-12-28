"""Runtime-independent boundary for authorized tool execution."""

from typing import Protocol

from icm_platform.application.tool_authorization import (
    ToolAuthorizationApplicationService,
)
from icm_platform.domain.agents import AgentRevision
from icm_platform.domain.primitives import FrozenObject, ToolId
from icm_platform.domain.tools import (
    AuthorizationOutcome,
    ToolInvocation,
)


class ToolExecutor(Protocol):
    """Execute operations for one registered tool."""

    def execute(self, invocation: ToolInvocation) -> FrozenObject:
        """Execute an authorized invocation and return JSON-compatible output."""


class ToolExecutorRegistry(Protocol):
    """Resolve executors for registered tools."""

    def get(self, tool_id: ToolId) -> ToolExecutor | None:
        """Retrieve the executor registered for a tool."""


class ToolAuthorizationError(Exception):
    """Raised when a tool invocation is not authorized."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__("Tool invocation was not authorized.")


class ToolNotExecutableError(Exception):
    """Raised when a registered tool has no available executor."""

    def __init__(self) -> None:
        super().__init__("No executor is registered for this tool.")


class ToolGatewayApplicationService:
    """Authorize and dispatch tool invocations through platform policy."""

    def __init__(
        self,
        authorization: ToolAuthorizationApplicationService,
        executors: ToolExecutorRegistry,
    ) -> None:
        self._authorization = authorization
        self._executors = executors

    def invoke(
        self,
        agent_revision: AgentRevision,
        invocation: ToolInvocation,
    ) -> FrozenObject:
        """Authorize an invocation before dispatching it."""
        decision = self._authorization.authorize(agent_revision, invocation)

        if decision.outcome != AuthorizationOutcome.ALLOW:
            raise ToolAuthorizationError(decision.reason)

        executor = self._executors.get(invocation.tool_id)

        if executor is None:
            raise ToolNotExecutableError()

        return executor.execute(invocation)
