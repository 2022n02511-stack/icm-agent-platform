"""Tests for the Gemini LangGraph model adapter."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from icm_platform.infrastructure.runtimes.langgraph.gemini import (
    GeminiLangGraphModel,
)


@pytest.fixture
def sdk_client(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Provide a mocked Google GenAI client."""
    client = MagicMock()
    client.aio.models.generate_content = AsyncMock(
        return_value=SimpleNamespace(text="Gemini response")
    )
    client.aio.aclose = AsyncMock()

    monkeypatch.setattr(
        "icm_platform.infrastructure.runtimes.langgraph.gemini.genai.Client",
        MagicMock(return_value=client),
    )
    return client


def test_generate_sends_prompts_and_model_configuration(
    sdk_client: MagicMock,
) -> None:
    model = GeminiLangGraphModel(
        model_name="gemini-test",
        api_key="test-secret",
        parameters={
            "temperature": 0.2,
            "top_p": 0.8,
            "top_k": 20,
            "max_tokens": 512,
            "stop_sequences": ["END"],
        },
    )

    import asyncio

    result = asyncio.run(
        model.generate(
            system_prompt="Follow the instructions.",
            user_prompt="Hello",
        )
    )

    assert result == "Gemini response"

    call = sdk_client.aio.models.generate_content.call_args
    assert call.kwargs["model"] == "gemini-test"
    assert call.kwargs["contents"] == "Hello"

    config = call.kwargs["config"]
    assert config.system_instruction == "Follow the instructions."
    assert config.temperature == 0.2
    assert config.top_p == 0.8
    assert config.top_k == 20
    assert config.max_output_tokens == 512
    assert config.stop_sequences == ["END"]


@pytest.mark.parametrize(
    ("model_name", "api_key"),
    [
        ("", "test-secret"),
        ("gemini-test", ""),
    ],
)
def test_rejects_empty_model_configuration(
    model_name: str,
    api_key: str,
) -> None:
    with pytest.raises(ValueError):
        GeminiLangGraphModel(
            model_name=model_name,
            api_key=api_key,
            parameters={},
        )


def test_rejects_unsupported_generation_parameter() -> None:
    with pytest.raises(ValueError, match="Unsupported Gemini parameter"):
        GeminiLangGraphModel(
            model_name="gemini-test",
            api_key="test-secret",
            parameters={"unknown_option": True},
        )


def test_generation_failure_does_not_expose_provider_error(
    sdk_client: MagicMock,
) -> None:
    sdk_client.aio.models.generate_content.side_effect = RuntimeError(
        "private-api-key-value"
    )

    model = GeminiLangGraphModel(
        model_name="gemini-test",
        api_key="test-secret",
        parameters={},
    )

    import asyncio

    with pytest.raises(RuntimeError, match="Gemini generation request failed") as error:
        asyncio.run(
            model.generate(
                system_prompt="Instructions",
                user_prompt="Hello",
            )
        )

    assert "private-api-key-value" not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__ is True


def test_rejects_response_without_text(sdk_client: MagicMock) -> None:
    sdk_client.aio.models.generate_content.return_value = SimpleNamespace(text=None)

    model = GeminiLangGraphModel(
        model_name="gemini-test",
        api_key="test-secret",
        parameters={},
    )

    import asyncio

    with pytest.raises(RuntimeError, match="no text response"):
        asyncio.run(
            model.generate(
                system_prompt="Instructions",
                user_prompt="Hello",
            )
        )


def test_closes_async_client(sdk_client: MagicMock) -> None:
    model = GeminiLangGraphModel(
        model_name="gemini-test",
        api_key="test-secret",
        parameters={},
    )

    import asyncio

    asyncio.run(model.aclose())

    sdk_client.aio.aclose.assert_awaited_once()


def test_closes_sync_client(sdk_client: MagicMock) -> None:
    model = GeminiLangGraphModel(
        model_name="gemini-test",
        api_key="test-secret",
        parameters={},
    )

    model.close()

    sdk_client.close.assert_called_once()


def test_passes_custom_base_url_to_sdk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MagicMock()
    client.aio.models.generate_content = AsyncMock(
        return_value=SimpleNamespace(text="response")
    )
    client.aio.aclose = AsyncMock()

    client_constructor = MagicMock(return_value=client)
    monkeypatch.setattr(
        "icm_platform.infrastructure.runtimes.langgraph.gemini.genai.Client",
        client_constructor,
    )

    GeminiLangGraphModel(
        model_name="gemini-test",
        api_key="test-secret",
        parameters={},
        base_url="https://example.invalid",
    )

    http_options = client_constructor.call_args.kwargs["http_options"]
    assert http_options.base_url == "https://example.invalid"


def test_client_initialization_failure_does_not_expose_provider_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "icm_platform.infrastructure.runtimes.langgraph.gemini.genai.Client",
        MagicMock(side_effect=RuntimeError("private-api-key-value")),
    )

    with pytest.raises(
        RuntimeError,
        match="Gemini client initialization failed",
    ) as error:
        GeminiLangGraphModel(
            model_name="gemini-test",
            api_key="test-secret",
            parameters={},
        )

    assert "private-api-key-value" not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__ is True
