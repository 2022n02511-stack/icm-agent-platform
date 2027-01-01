"""Application boundary for runtime adapters."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

from icm_platform.application.execution_preparation import (
    ResolvedExecutionContext,
)
from icm_platform.application.execution_workspace_preparation import (
    PreparedExecutionWorkspace,
)
from icm_platform.application.tool_invocation import ToolInvoker
from icm_platform.domain.executions import ExecutionPolicy
from icm_platform.domain.primitives import ExecutionId, FrozenObject
from icm_platform.domain.runtimes import (
    PreparedExecution,
    RuntimeCapabilities,
    RuntimeEvent,
    ValidationResult,
)


@dataclass(frozen=True, slots=True)
class RuntimeInvocation:
    """Resolved, isolated input supplied to a runtime adapter."""

    execution_id: ExecutionId
    resolved_context: ResolvedExecutionContext
    workspace: PreparedExecutionWorkspace
    input: FrozenObject
    policy: ExecutionPolicy
    tool_invoker: ToolInvoker


class RuntimeAdapter(Protocol):
    """Framework-independent contract implemented by runtime adapters."""

    async def capabilities(self) -> RuntimeCapabilities: ...

    async def validate(self, invocation: RuntimeInvocation) -> ValidationResult: ...

    async def prepare(self, invocation: RuntimeInvocation) -> PreparedExecution: ...

    def execute(self, prepared: PreparedExecution) -> AsyncIterator[RuntimeEvent]: ...

    async def cancel(self, prepared: PreparedExecution) -> None: ...

    async def cleanup(self, prepared: PreparedExecution) -> None: ...
