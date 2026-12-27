"""Provider registry for LangGraph model implementations."""

from collections.abc import Mapping
from typing import Protocol

from icm_platform.domain.model_configs import ModelConfigSnapshot
from icm_platform.domain.primitives import ProviderId
from icm_platform.infrastructure.runtimes.langgraph.model import (
    LangGraphModel,
)


class LangGraphModelFactory(Protocol):
    """Create a LangGraph-compatible model from a model snapshot.

    Implementations must either return a fully initialized model or release
    partially acquired resources before raising.
    """

    def create(self, snapshot: ModelConfigSnapshot) -> LangGraphModel: ...


class ProviderLangGraphModelResolver:
    """Resolve provider models using explicit provider-ID registrations."""

    def __init__(
        self,
        providers: Mapping[ProviderId, LangGraphModelFactory],
    ) -> None:
        if not providers:
            raise ValueError("At least one model provider must be registered.")

        self._providers = dict(providers)

    def resolve(self, snapshot: ModelConfigSnapshot) -> LangGraphModel:
        """Resolve the provider registered for the snapshot's provider ID."""
        factory = self._providers.get(snapshot.provider_id)

        if factory is None:
            raise LookupError(
                f"No LangGraph model provider registered for provider ID: "
                f"{snapshot.provider_id}"
            )

        return factory.create(snapshot)
