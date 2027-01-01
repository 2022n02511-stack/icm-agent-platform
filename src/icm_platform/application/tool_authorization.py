"""Application service for runtime-independent tool authorization."""

from dataclasses import dataclass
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


@dataclass(frozen=True, slots=True)
class ToolAuthorizationResult:
    """Authorization decision together with its resolved tool definition."""

    tool: ToolDefinition | None
    decision: AuthorizationDecision


class AgentToolDefinitionProvider(Protocol):
    """Resolve model-visible tool definitions for an exact agent revision."""

    def for_agent_revision(
        self,
        agent_revision: AgentRevision,
    ) -> tuple[ToolDefinition, ...]:
        """Return registered definitions corresponding to the revision's grants."""


class RepositoryAgentToolDefinitionProvider:
    """Resolve registered tool definitions granted to an agent revision."""

    def __init__(self, repository: ToolRepository) -> None:
        self._repository = repository

    def for_agent_revision(
        self,
        agent_revision: AgentRevision,
    ) -> tuple[ToolDefinition, ...]:
        """Return existing definitions for the revision's granted tools."""
        definitions = []

        for grant in agent_revision.tool_grants:
            definition = self._repository.get(grant.tool_id)
            if definition is not None:
                definitions.append(definition)

        return tuple(definitions)


class ToolAuthorizationApplicationService:
    """Evaluate tool invocations against registered definitions and grants."""

    def __init__(self, repository: ToolRepository) -> None:
        self._repository = repository

    def evaluate(
        self,
        agent_revision: AgentRevision,
        invocation: ToolInvocation,
    ) -> ToolAuthorizationResult:
        """Authorize an invocation using the exact agent revision supplied."""
        tool = self._repository.get(invocation.tool_id)

        if tool is None:
            return ToolAuthorizationResult(
                tool=tool,
                decision=AuthorizationDecision(
                    outcome=AuthorizationOutcome.DENY,
                    reason="Tool is not registered.",
                ),
            )

        if invocation.operation not in tool.operations:
            return ToolAuthorizationResult(
                tool=tool,
                decision=AuthorizationDecision(
                    outcome=AuthorizationOutcome.DENY,
                    reason="Operation is not supported by the tool.",
                ),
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
            return ToolAuthorizationResult(
                tool=tool,
                decision=AuthorizationDecision(
                    outcome=AuthorizationOutcome.DENY,
                    reason="Agent revision has no grant for this tool.",
                ),
            )

        if invocation.operation not in grant.allowed_operations:
            return ToolAuthorizationResult(
                tool=tool,
                decision=AuthorizationDecision(
                    outcome=AuthorizationOutcome.DENY,
                    reason="Operation is not granted to this agent revision.",
                ),
            )

        if invocation.operation in tool.approval_required_operations:
            return ToolAuthorizationResult(
                tool=tool,
                decision=AuthorizationDecision(
                    outcome=AuthorizationOutcome.APPROVAL_REQUIRED,
                    reason="Human approval is required for this tool operation.",
                ),
            )

        return ToolAuthorizationResult(
            tool=tool,
            decision=AuthorizationDecision(
                outcome=AuthorizationOutcome.ALLOW,
                reason="Tool operation is authorized.",
            ),
        )

    def authorize(
        self,
        agent_revision: AgentRevision,
        invocation: ToolInvocation,
    ) -> AuthorizationDecision:
        """Return only the authorization decision."""
        return self.evaluate(agent_revision, invocation).decision
