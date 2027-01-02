"""Provider-neutral model interfaces for LangGraph workflows."""

from collections.abc import Sequence
from typing import Protocol

from langchain_core.messages import AIMessage, BaseMessage

from icm_platform.domain.model_configs import ModelConfigSnapshot


class ModelToolDefinition(Protocol):
    """A single authorized tool operation exposed to the model."""

    @property
    def name(self) -> str:
        """Return the provider-facing function name."""
        ...

    @property
    def description(self) -> str:
        """Return the operation description."""
        ...

    @property
    def parameters(self) -> dict[str, object]:
        """Return the JSON Schema for operation arguments."""
        ...


class LangGraphModel(Protocol):
    """Minimal asynchronous model interface required by the workflow."""

    async def generate(
        self,
        *,
        messages: Sequence[BaseMessage],
        tools: Sequence[ModelToolDefinition] = (),
    ) -> AIMessage:
        """Generate an assistant response, optionally containing tool calls."""
        ...

    async def aclose(self) -> None:
        """Release resources owned by the model implementation."""
        ...


class LangGraphModelResolver(Protocol):
    """Resolve a model implementation from an immutable model snapshot."""

    def resolve(self, snapshot: ModelConfigSnapshot) -> LangGraphModel:
        """Return the model implementation for the supplied snapshot."""
        ...
