"""Provider-neutral model interfaces for LangGraph workflows."""

from typing import Protocol

from icm_platform.domain.model_configs import ModelConfigSnapshot


class LangGraphModel(Protocol):
    """Minimal asynchronous model interface required by the workflow."""

    async def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        """Generate a text response from system and user prompts."""
        ...

    async def aclose(self) -> None:
        """Release resources owned by the model implementation."""
        ...


class LangGraphModelResolver(Protocol):
    """Resolve a model implementation from an immutable model snapshot."""

    def resolve(self, snapshot: ModelConfigSnapshot) -> LangGraphModel:
        """Return the model implementation for the supplied snapshot."""
        ...
