"""Tests for the runtime-independent tool gateway."""

from datetime import UTC, datetime

import pytest

from icm_platform.application.tool_authorization import (
    ToolAuthorizationApplicationService,
    ToolAuthorizationResult,
)
from icm_platform.application.tool_gateway import (
    ToolArgumentValidationError,
    ToolAuthorizationError,
    ToolGatewayApplicationService,
    ToolNotExecutableError,
)
from icm_platform.domain.agents import AgentRevision
from icm_platform.domain.primitives import FrozenObject, ToolId
from icm_platform.domain.tools import (
    AuthorizationDecision,
    AuthorizationOutcome,
    ToolDefinition,
    ToolGrant,
    ToolInvocation,
)


class FakeToolRepository:
    """In-memory registered tool repository."""

    def __init__(self, tool: ToolDefinition) -> None:
        self.tool = tool

    def get(self, tool_id: ToolId) -> ToolDefinition | None:
        return self.tool if self.tool.id == tool_id else None


class FakeExecutor:
    """In-memory executor that records dispatched invocations."""

    def __init__(self) -> None:
        self.invocations: list[ToolInvocation] = []

    def execute(self, invocation: ToolInvocation) -> FrozenObject:
        self.invocations.append(invocation)
        return FrozenObject(())


class FakeExecutorRegistry:
    """In-memory tool executor registry."""

    def __init__(self, executor: FakeExecutor | None = None) -> None:
        self.executor = executor

    def get(self, tool_id: ToolId) -> FakeExecutor | None:
        return self.executor


def make_tool() -> ToolDefinition:
    return ToolDefinition(
        id="filesystem",
        name="Filesystem",
        description="Read and write files.",
        operations=("read", "write"),
        operation_schemas={
            "read": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    )


def make_revision(grant: bool = True) -> AgentRevision:
    grants = (
        (ToolGrant(tool_id="filesystem", allowed_operations=("read", "write")),)
        if grant
        else ()
    )
    return AgentRevision(
        id="agent-revision-1",
        agent_id="agent-1",
        revision_number=1,
        name="Research Agent",
        runtime_id="langgraph",
        model_config_snapshot_id="model-config-1",
        configuration={},
        tool_grants=grants,
        created_at=datetime(2026, 12, 24, tzinfo=UTC),
    )


def make_invocation() -> ToolInvocation:
    return ToolInvocation(
        execution_id="execution-1",
        tool_id="filesystem",
        operation="read",
        arguments={"path": "report.txt"},
    )


def make_gateway(
    executor: FakeExecutor | None,
) -> ToolGatewayApplicationService:
    authorization = ToolAuthorizationApplicationService(FakeToolRepository(make_tool()))
    return ToolGatewayApplicationService(
        authorization,
        FakeExecutorRegistry(executor),
    )


def test_authorized_invocation_is_dispatched() -> None:
    executor = FakeExecutor()
    gateway = make_gateway(executor)
    invocation = make_invocation()

    result = gateway.invoke(make_revision(), invocation)

    assert result == FrozenObject(())
    assert executor.invocations == [invocation]


def test_denied_invocation_is_never_dispatched() -> None:
    executor = FakeExecutor()
    gateway = make_gateway(executor)

    with pytest.raises(ToolAuthorizationError):
        gateway.invoke(make_revision(grant=False), make_invocation())

    assert executor.invocations == []


def test_rejects_invalid_arguments_without_dispatch() -> None:
    executor = FakeExecutor()
    gateway = make_gateway(executor)

    invocation = ToolInvocation(
        execution_id="execution-1",
        tool_id="filesystem",
        operation="read",
        arguments={"path": 123},
    )

    with pytest.raises(ToolArgumentValidationError):
        gateway.invoke(make_revision(), invocation)

    assert executor.invocations == []


def test_rejects_invocation_without_operation_schema() -> None:
    executor = FakeExecutor()
    gateway = make_gateway(executor)

    invocation = ToolInvocation(
        execution_id="execution-1",
        tool_id="filesystem",
        operation="write",
        arguments={"path": "report.txt"},
    )

    with pytest.raises(ToolArgumentValidationError):
        gateway.invoke(make_revision(), invocation)

    assert executor.invocations == []


def test_rejects_unauthorized_operation_before_schema_validation() -> None:
    executor = FakeExecutor()
    gateway = make_gateway(executor)

    invocation = ToolInvocation(
        execution_id="execution-1",
        tool_id="filesystem",
        operation="write",
        arguments={"unexpected": "value"},
    )

    revision = make_revision().model_copy(
        update={
            "tool_grants": (
                ToolGrant(
                    tool_id="filesystem",
                    allowed_operations=("read",),
                ),
            )
        }
    )

    with pytest.raises(ToolAuthorizationError):
        gateway.invoke(revision, invocation)

    assert executor.invocations == []


def test_missing_executor_rejects_authorized_invocation() -> None:
    gateway = make_gateway(None)

    with pytest.raises(ToolNotExecutableError):
        gateway.invoke(make_revision(), make_invocation())


def test_unsupported_operation_is_never_dispatched() -> None:
    executor = FakeExecutor()
    gateway = make_gateway(executor)
    invocation = make_invocation().model_copy(update={"operation": "delete"})

    with pytest.raises(ToolAuthorizationError):
        gateway.invoke(make_revision(), invocation)

    assert executor.invocations == []


def test_approval_required_invocation_is_never_dispatched() -> None:
    executor = FakeExecutor()
    authorization = ToolAuthorizationApplicationService(FakeToolRepository(make_tool()))

    def require_approval(agent_revision, invocation):
        return ToolAuthorizationResult(
            tool=make_tool(),
            decision=AuthorizationDecision(
                outcome=AuthorizationOutcome.APPROVAL_REQUIRED,
                reason="Human approval is required.",
            ),
        )

    authorization.evaluate = require_approval  # type: ignore[method-assign]

    gateway = ToolGatewayApplicationService(
        authorization,
        FakeExecutorRegistry(executor),
    )

    with pytest.raises(ToolAuthorizationError):
        gateway.invoke(make_revision(), make_invocation())

    assert executor.invocations == []
