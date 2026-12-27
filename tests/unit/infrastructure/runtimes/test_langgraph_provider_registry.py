"""Tests for the LangGraph provider registry."""

from unittest.mock import MagicMock

import pytest

from icm_platform.domain.model_configs import ModelConfigSnapshot
from icm_platform.domain.primitives import utc_now
from icm_platform.infrastructure.runtimes.langgraph.provider_registry import (
    ProviderLangGraphModelResolver,
)


def make_snapshot(
    provider_id: str = "provider-gemini",
) -> ModelConfigSnapshot:
    return ModelConfigSnapshot(
        id="snapshot-1",
        provider_id=provider_id,
        model_name="gemini-2.5-flash",
        parameters={},
        credential_ref="env://GEMINI_TEST_API_KEY",
        base_url=None,
        created_at=utc_now(),
    )


def test_resolves_factory_by_exact_provider_id() -> None:
    gemini_factory = MagicMock()
    gemini_model = MagicMock()
    gemini_factory.create.return_value = gemini_model

    other_factory = MagicMock()

    resolver = ProviderLangGraphModelResolver(
        {
            "provider-gemini": gemini_factory,
            "provider-other": other_factory,
        }
    )

    snapshot = make_snapshot("provider-gemini")

    assert resolver.resolve(snapshot) is gemini_model
    gemini_factory.create.assert_called_once_with(snapshot)
    other_factory.create.assert_not_called()


def test_rejects_unknown_provider_id() -> None:
    factory = MagicMock()
    resolver = ProviderLangGraphModelResolver({"provider-gemini": factory})

    with pytest.raises(LookupError, match="No LangGraph model provider"):
        resolver.resolve(make_snapshot("provider-unknown"))

    factory.create.assert_not_called()


def test_rejects_empty_provider_registry() -> None:
    with pytest.raises(ValueError, match="At least one"):
        ProviderLangGraphModelResolver({})


def test_copies_provider_registry_at_construction() -> None:
    factory = MagicMock()
    providers = {"provider-gemini": factory}

    resolver = ProviderLangGraphModelResolver(providers)
    providers.clear()

    snapshot = make_snapshot()

    resolver.resolve(snapshot)

    factory.create.assert_called_once_with(snapshot)


def test_propagates_provider_factory_errors() -> None:
    factory = MagicMock()
    factory.create.side_effect = RuntimeError("Provider initialization failed.")

    resolver = ProviderLangGraphModelResolver({"provider-gemini": factory})

    with pytest.raises(RuntimeError, match="Provider initialization failed"):
        resolver.resolve(make_snapshot())
