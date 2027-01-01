"""Runtime-independent boundary for authorized tool execution."""

from typing import Protocol

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from icm_platform.application.tool_authorization import (
    ToolAuthorizationApplicationService,
    ToolAuthorizationResult,
)
from icm_platform.domain.agents import AgentRevision
from icm_platform.domain.primitives import (
    FrozenObject,
    ToolId,
    thaw_json,
)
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


class ToolArgumentValidationError(Exception):
    """Raised when invocation arguments do not match the registered schema."""

    def __init__(self, operation: str) -> None:
        self.operation = operation
        super().__init__(
            f"Arguments do not match the schema for operation '{operation}'."
        )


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

    def evaluate(
        self,
        agent_revision: AgentRevision,
        invocation: ToolInvocation,
    ) -> ToolAuthorizationResult:
        """Evaluate authorization before invocation reservation or dispatch."""
        return self._authorization.evaluate(agent_revision, invocation)

    def invoke(
        self,
        agent_revision: AgentRevision,
        invocation: ToolInvocation,
    ) -> FrozenObject:
        """Authorize an invocation before dispatching it."""
        result = self.evaluate(agent_revision, invocation)
        decision = result.decision

        if decision.outcome != AuthorizationOutcome.ALLOW:
            raise ToolAuthorizationError(decision.reason)

        tool = result.tool
        if tool is None:
            raise ToolAuthorizationError("Tool is not registered.")

        schema = tool.operation_schemas.get(invocation.operation)

        if not isinstance(schema, FrozenObject):
            raise ToolArgumentValidationError(invocation.operation)

        thawed_schema = thaw_json(schema)
        if not isinstance(thawed_schema, dict):
            raise ToolArgumentValidationError(invocation.operation)

        try:
            Draft202012Validator(thawed_schema).validate(
                thaw_json(invocation.arguments)
            )
        except ValidationError as exc:
            raise ToolArgumentValidationError(invocation.operation) from exc

        executor = self._executors.get(invocation.tool_id)

        if executor is None:
            raise ToolNotExecutableError()

        return executor.execute(invocation)
