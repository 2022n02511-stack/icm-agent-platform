"""Application service for runtime-independent tool authorization."""

from typing import Protocol

from icm_platform.domain.agents import AgentRevision
from icm_platform.domain.primitives import ToolId
from icm_platform.domain.tools import (
    AuthorizationDecision,
    AuthorizationOutcome,
    ToolDefinition,
    ToolInvocation,
)


class ToolRepository(Protocol):
    """Persistence contract for registered tools."""

    def get(self, tool_id: ToolId) -> ToolDefinition | None:
        """Retrieve a registered tool by identity."""


class ToolAuthorizationApplicationService:
    """Evaluate tool invocations against registered definitions and grants."""

    def __init__(self, repository: ToolRepository) -> None:
        self._repository = repository

    def authorize(
        self,
        agent_revision: AgentRevision,
        invocation: ToolInvocation,
    ) -> AuthorizationDecision:
        """Authorize an invocation using the exact agent revision supplied."""
        tool = self._repository.get(invocation.tool_id)

        if tool is None:
            return AuthorizationDecision(
                outcome=AuthorizationOutcome.DENY,
                reason="Tool is not registered.",
            )

        if invocation.operation not in tool.operations:
            return AuthorizationDecision(
                outcome=AuthorizationOutcome.DENY,
                reason="Operation is not supported by the tool.",
            )

        grant = next(
            (
                item
                for item in agent_revision.tool_grants
                if item.tool_id == invocation.tool_id
            ),
            None,
        )

        if grant is None:
            return AuthorizationDecision(
                outcome=AuthorizationOutcome.DENY,
                reason="Agent revision has no grant for this tool.",
            )

        if invocation.operation not in grant.allowed_operations:
            return AuthorizationDecision(
                outcome=AuthorizationOutcome.DENY,
                reason="Operation is not granted to this agent revision.",
            )

        if invocation.operation in tool.approval_required_operations:
            return AuthorizationDecision(
                outcome=AuthorizationOutcome.APPROVAL_REQUIRED,
                reason="Human approval is required for this tool operation.",
            )

        return AuthorizationDecision(
            outcome=AuthorizationOutcome.ALLOW,
            reason="Tool operation is authorized.",
        )
