"""Tests for the Gemini model factory."""

from unittest.mock import MagicMock

import pytest

from icm_platform.domain.model_configs import ModelConfigSnapshot
from icm_platform.domain.primitives import utc_now
from icm_platform.infrastructure.runtimes.langgraph.gemini import (
    GeminiLangGraphModel,
    GeminiLangGraphModelFactory,
)


def make_snapshot(
    *,
    credential_ref: str | None = "env://GEMINI_TEST_API_KEY",
) -> ModelConfigSnapshot:
    return ModelConfigSnapshot(
        id="snapshot-1",
        provider_id="provider-gemini",
        model_name="gemini-2.5-flash",
        parameters={"temperature": 0.2, "max_tokens": 512},
        credential_ref=credential_ref,
        base_url=None,
        created_at=utc_now(),
    )


def test_factory_resolves_explicit_snapshot_credential(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    credential_resolver = MagicMock()
    credential_resolver.resolve.return_value = "resolved-test-secret"

    client = MagicMock()
    client.aio.aclose = MagicMock()

    client_constructor = MagicMock(return_value=client)
    monkeypatch.setattr(
        "icm_platform.infrastructure.runtimes.langgraph.gemini.genai.Client",
        client_constructor,
    )

    factory = GeminiLangGraphModelFactory(credential_resolver)
    model = factory.create(make_snapshot())

    assert isinstance(model, GeminiLangGraphModel)
    credential_resolver.resolve.assert_called_once_with("env://GEMINI_TEST_API_KEY")
    client_constructor.assert_called_once()

    assert client_constructor.call_args.kwargs["api_key"] == ("resolved-test-secret")


def test_factory_passes_snapshot_model_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    credential_resolver = MagicMock()
    credential_resolver.resolve.return_value = "resolved-test-secret"

    client = MagicMock()
    client.aio.aclose = MagicMock()

    client_constructor = MagicMock(return_value=client)
    monkeypatch.setattr(
        "icm_platform.infrastructure.runtimes.langgraph.gemini.genai.Client",
        client_constructor,
    )

    snapshot = make_snapshot()
    model = GeminiLangGraphModelFactory(credential_resolver).create(snapshot)

    assert model._model_name == snapshot.model_name
    assert model._config_values["temperature"] == 0.2
    assert model._config_values["maxOutputTokens"] == 512


def test_factory_rejects_missing_credential_reference() -> None:
    credential_resolver = MagicMock()
    factory = GeminiLangGraphModelFactory(credential_resolver)

    with pytest.raises(ValueError, match="no credential reference"):
        factory.create(make_snapshot(credential_ref=None))

    credential_resolver.resolve.assert_not_called()


def test_factory_propagates_credential_resolution_failure() -> None:
    credential_resolver = MagicMock()
    credential_resolver.resolve.side_effect = LookupError("Credential unavailable.")

    factory = GeminiLangGraphModelFactory(credential_resolver)

    with pytest.raises(LookupError, match="Credential unavailable"):
        factory.create(make_snapshot())
