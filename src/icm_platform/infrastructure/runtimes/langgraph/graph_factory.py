"""Factory boundary for constructing LangGraph workflows."""

from collections.abc import AsyncIterator, Mapping
from typing import Protocol

from icm_platform.application.runtime_adapter import RuntimeInvocation


class LangGraphRunnable(Protocol):
    """Minimal interface required from a compiled LangGraph workflow."""

    def astream(
        self,
        input: Mapping[str, object],
        *,
        stream_mode: str,
        version: str,
    ) -> AsyncIterator[Mapping[str, object]]: ...


class LangGraphFactory(Protocol):
    """Construct a compiled LangGraph workflow for an invocation."""

    def build(self, invocation: RuntimeInvocation) -> LangGraphRunnable: ...
