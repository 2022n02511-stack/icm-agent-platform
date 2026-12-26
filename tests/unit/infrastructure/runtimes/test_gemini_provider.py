"""Tests for Gemini provider registration."""

from unittest.mock import MagicMock

import pytest

from icm_platform.domain.model_configs import ModelConfigSnapshot
from icm_platform.domain.primitives import utc_now
from icm_platform.infrastructure.runtimes.langgraph.gemini import (
    GeminiLangGraphModel,
)
from icm_platform.infrastructure.runtimes.langgraph.gemini_provider import (
    create_gemini_model_resolver,
)


def test_gemini_registration_resolves_configured_provider_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    credential_resolver = MagicMock()
    credential_resolver.resolve.return_value = "test-secret"

    client = MagicMock()
    client.aio.aclose = MagicMock()

    monkeypatch.setattr(
        "icm_platform.infrastructure.runtimes.langgraph.gemini.genai.Client",
        MagicMock(return_value=client),
    )

    resolver = create_gemini_model_resolver(
        provider_id="custom-gemini-provider",
        credential_resolver=credential_resolver,
    )

    snapshot = ModelConfigSnapshot(
        id="snapshot-1",
        provider_id="custom-gemini-provider",
        model_name="gemini-2.5-flash",
        parameters={"temperature": 0.3},
        credential_ref="env://GEMINI_TEST_API_KEY",
        base_url=None,
        created_at=utc_now(),
    )

    model = resolver.resolve(snapshot)

    assert isinstance(model, GeminiLangGraphModel)
    credential_resolver.resolve.assert_called_once_with("env://GEMINI_TEST_API_KEY")


def test_gemini_registration_does_not_claim_other_provider_ids() -> None:
    resolver = create_gemini_model_resolver(
        provider_id="custom-gemini-provider",
        credential_resolver=MagicMock(),
    )

    snapshot = ModelConfigSnapshot(
        id="snapshot-2",
        provider_id="another-provider",
        model_name="some-model",
        parameters={},
        credential_ref="env://OTHER_API_KEY",
        base_url=None,
        created_at=utc_now(),
    )

    with pytest.raises(LookupError, match="No LangGraph model provider"):
        resolver.resolve(snapshot)
