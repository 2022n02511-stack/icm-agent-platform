"""In-memory registry for explicitly registered tool executors."""

from icm_platform.application.tool_gateway import ToolExecutor
from icm_platform.domain.primitives import ToolId


class InMemoryToolExecutorRegistry:
    """Resolve explicitly registered executors by tool identity."""

    def __init__(self) -> None:
        self._executors: dict[ToolId, ToolExecutor] = {}

    def register(self, tool_id: ToolId, executor: ToolExecutor) -> None:
        """Register an executor without allowing silent replacement."""
        if tool_id in self._executors:
            raise ValueError(f"Executor already registered for tool: {tool_id}")

        self._executors[tool_id] = executor

    def get(self, tool_id: ToolId) -> ToolExecutor | None:
        """Retrieve the executor registered for a tool."""
        return self._executors.get(tool_id)
