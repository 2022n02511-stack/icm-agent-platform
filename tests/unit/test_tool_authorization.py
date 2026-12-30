"""Tests for tool authorization application service."""

from datetime import UTC, datetime

import pytest

from icm_platform.application.tool_authorization import (
    ToolAuthorizationApplicationService,
)
from icm_platform.domain.agents import AgentRevision
from icm_platform.domain.primitives import ToolId
from icm_platform.domain.tools import (
    AuthorizationOutcome,
    ToolDefinition,
    ToolGrant,
    ToolInvocation,
)


class FakeToolRepository:
    """In-memory tool repository for authorization tests."""

    def __init__(self, tool: ToolDefinition | None = None) -> None:
        self.tool = tool

    def get(self, tool_id: ToolId) -> ToolDefinition | None:
        if self.tool is not None and self.tool.id == tool_id:
            return self.tool
        return None


def make_tool() -> ToolDefinition:
    return ToolDefinition(
        id="filesystem",
        name="Filesystem",
        description="Read and write files.",
        operations=("read", "write"),
    )


def make_revision(
    grants: tuple[ToolGrant, ...] = (),
) -> AgentRevision:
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


def make_invocation(operation: str = "read") -> ToolInvocation:
    return ToolInvocation(
        execution_id="execution-1",
        tool_id="filesystem",
        operation=operation,
        arguments={},
    )


def make_grant(
    operations: tuple[str, ...] = ("read",),
) -> ToolGrant:
    return ToolGrant(
        tool_id="filesystem",
        allowed_operations=operations,
    )


def test_authorizes_registered_and_granted_operation() -> None:
    service = ToolAuthorizationApplicationService(FakeToolRepository(make_tool()))

    decision = service.authorize(
        make_revision((make_grant(),)),
        make_invocation(),
    )

    assert decision.outcome is AuthorizationOutcome.ALLOW


def test_denies_unregistered_tool() -> None:
    service = ToolAuthorizationApplicationService(FakeToolRepository())

    decision = service.authorize(
        make_revision((make_grant(),)),
        make_invocation(),
    )

    assert decision.outcome is AuthorizationOutcome.DENY
    assert decision.reason == "Tool is not registered."


def test_denies_unsupported_operation() -> None:
    service = ToolAuthorizationApplicationService(FakeToolRepository(make_tool()))

    decision = service.authorize(
        make_revision((make_grant(("read", "write")),)),
        make_invocation("delete"),
    )

    assert decision.outcome is AuthorizationOutcome.DENY
    assert decision.reason == "Operation is not supported by the tool."


def test_denies_tool_without_agent_grant() -> None:
    service = ToolAuthorizationApplicationService(FakeToolRepository(make_tool()))

    decision = service.authorize(
        make_revision(),
        make_invocation(),
    )

    assert decision.outcome is AuthorizationOutcome.DENY
    assert decision.reason == "Agent revision has no grant for this tool."


def test_denies_operation_not_in_agent_grant() -> None:
    service = ToolAuthorizationApplicationService(FakeToolRepository(make_tool()))

    decision = service.authorize(
        make_revision((make_grant(("write",)),)),
        make_invocation("read"),
    )

    assert decision.outcome is AuthorizationOutcome.DENY
    assert decision.reason == "Operation is not granted to this agent revision."


def test_tool_definition_has_no_approval_required_operations_by_default() -> None:
    tool = make_tool()

    assert tool.approval_required_operations == ()


def test_tool_definition_accepts_supported_approval_required_operation() -> None:
    tool = ToolDefinition(
        id="filesystem",
        name="Filesystem",
        description="Read and write files.",
        operations=("read", "write"),
        approval_required_operations=("write",),
    )

    assert tool.approval_required_operations == ("write",)


def test_tool_definition_rejects_unsupported_approval_required_operation() -> None:
    with pytest.raises(
        ValueError,
        match="Approval-required operations must be supported by the tool",
    ):
        ToolDefinition(
            id="filesystem",
            name="Filesystem",
            description="Read and write files.",
            operations=("read", "write"),
            approval_required_operations=("delete",),
        )


def test_tool_definition_rejects_duplicate_approval_required_operations() -> None:
    with pytest.raises(
        ValueError,
        match="Approval-required operations must be unique",
    ):
        ToolDefinition(
            id="filesystem",
            name="Filesystem",
            description="Read and write files.",
            operations=("read", "write"),
            approval_required_operations=("write", "write"),
        )


def test_tool_definition_rejects_blank_approval_required_operation() -> None:
    with pytest.raises(
        ValueError,
        match="Approval-required operations must not be empty",
    ):
        ToolDefinition(
            id="filesystem",
            name="Filesystem",
            description="Read and write files.",
            operations=("read", "write"),
            approval_required_operations=(" ",),
        )


def test_authorize_requires_approval_for_configured_operation() -> None:
    tool = ToolDefinition(
        id=ToolId("filesystem"),
        name="Filesystem",
        description="Read and write files.",
        operations=("read", "write"),
        approval_required_operations=("write",),
    )
    service = ToolAuthorizationApplicationService(FakeToolRepository(tool))
    decision = service.authorize(
        make_revision((make_grant(operations=("read", "write")),)),
        make_invocation(operation="write"),
    )

    assert decision.outcome is AuthorizationOutcome.APPROVAL_REQUIRED
    assert decision.reason == "Human approval is required for this tool operation."
