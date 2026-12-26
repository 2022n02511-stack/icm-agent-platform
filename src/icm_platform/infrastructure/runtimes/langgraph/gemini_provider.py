"""Gemini provider registration for LangGraph."""

from icm_platform.domain.primitives import ProviderId
from icm_platform.infrastructure.credentials import CredentialResolver
from icm_platform.infrastructure.runtimes.langgraph.gemini import (
    GeminiLangGraphModelFactory,
)
from icm_platform.infrastructure.runtimes.langgraph.provider_registry import (
    ProviderLangGraphModelResolver,
)


def create_gemini_model_resolver(
    *,
    provider_id: ProviderId,
    credential_resolver: CredentialResolver,
) -> ProviderLangGraphModelResolver:
    """Create a resolver with Gemini registered under the supplied provider ID."""
    return ProviderLangGraphModelResolver(
        {
            provider_id: GeminiLangGraphModelFactory(credential_resolver),
        }
    )
