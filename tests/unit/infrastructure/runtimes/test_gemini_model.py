"""Tests for the Gemini LangGraph model adapter."""

import asyncio
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from icm_platform.infrastructure.runtimes.langgraph.gemini import (
    GeminiLangGraphModel,
)


@pytest.fixture
def sdk_client(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Provide a mocked Google GenAI client."""
    client = MagicMock()
    client.aio.models.generate_content = AsyncMock(
        return_value=SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(
                        parts=[
                            SimpleNamespace(
                                text="Gemini response",
                                function_call=None,
                            )
                        ]
                    )
                )
            ]
        )
    )
    client.aio.aclose = AsyncMock()

    monkeypatch.setattr(
        "icm_platform.infrastructure.runtimes.langgraph.gemini.genai.Client",
        MagicMock(return_value=client),
    )
    return client


@dataclass(frozen=True)
class FakeToolDefinition:
    """Provider-facing tool definition for adapter tests."""

    name: str
    description: str
    parameters: dict[str, object]


def create_model() -> GeminiLangGraphModel:
    """Create a model with test configuration."""
    return GeminiLangGraphModel(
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


def test_generate_sends_messages_and_model_configuration(
    sdk_client: MagicMock,
) -> None:
    model = create_model()

    result = asyncio.run(
        model.generate(
            messages=[
                SystemMessage(content="Follow the instructions."),
                HumanMessage(content="Hello"),
            ]
        )
    )

    assert isinstance(result, AIMessage)
    assert result.content == "Gemini response"

    call = sdk_client.aio.models.generate_content.call_args
    assert call.kwargs["model"] == "gemini-test"
    assert len(call.kwargs["contents"]) == 1
    assert call.kwargs["contents"][0].role == "user"
    assert call.kwargs["contents"][0].parts[0].text == "Hello"

    config = call.kwargs["config"]
    assert config.system_instruction == "Follow the instructions."
    assert config.temperature == 0.2
    assert config.top_p == 0.8
    assert config.top_k == 20
    assert config.max_output_tokens == 512
    assert config.stop_sequences == ["END"]
    assert config.automatic_function_calling.disable is True


def test_generate_sends_multiple_tool_declarations(
    sdk_client: MagicMock,
) -> None:
    model = create_model()

    tools = [
        FakeToolDefinition(
            name="read_file",
            description="Read a file.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        ),
        FakeToolDefinition(
            name="write_file",
            description="Write a file.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        ),
    ]

    asyncio.run(
        model.generate(
            messages=[HumanMessage(content="Read the configuration.")],
            tools=tools,
        )
    )

    config = sdk_client.aio.models.generate_content.call_args.kwargs["config"]
    declarations = config.tools[0].function_declarations

    assert [item.name for item in declarations] == ["read_file", "write_file"]
    assert declarations[0].description == "Read a file."
    assert declarations[0].parameters_json_schema["required"] == ["path"]


def test_generate_converts_multiple_tool_calls(
    sdk_client: MagicMock,
) -> None:
    sdk_client.aio.models.generate_content.return_value = SimpleNamespace(
        candidates=[
            SimpleNamespace(
                content=SimpleNamespace(
                    parts=[
                        SimpleNamespace(
                            text="Gemini response",
                            function_call=None,
                        ),
                        SimpleNamespace(
                            text=None,
                            function_call=SimpleNamespace(
                                id="call-1",
                                name="read_file",
                                args={"path": "README.md"},
                            ),
                        ),
                        SimpleNamespace(
                            text=None,
                            function_call=SimpleNamespace(
                                id="call-2",
                                name="inspect_file",
                                args={"path": "pyproject.toml"},
                            ),
                        ),
                    ]
                )
            )
        ]
    )

    result = asyncio.run(
        create_model().generate(
            messages=[HumanMessage(content="Inspect these files.")],
        )
    )

    assert result.content == "Gemini response"
    assert [call["id"] for call in result.tool_calls] == ["call-1", "call-2"]
    assert [call["name"] for call in result.tool_calls] == [
        "read_file",
        "inspect_file",
    ]


def test_generate_accepts_tool_call_only_response(
    sdk_client: MagicMock,
) -> None:
    sdk_client.aio.models.generate_content.return_value = SimpleNamespace(
        candidates=[
            SimpleNamespace(
                content=SimpleNamespace(
                    parts=[
                        SimpleNamespace(
                            text=None,
                            function_call=SimpleNamespace(
                                id="call-1",
                                name="read_file",
                                args={"path": "README.md"},
                            ),
                        )
                    ]
                )
            )
        ]
    )

    result = asyncio.run(
        create_model().generate(
            messages=[HumanMessage(content="Read README.md.")],
        )
    )

    assert result.content == ""
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0]["id"] == "call-1"


def test_generate_converts_tool_results_to_function_responses(
    sdk_client: MagicMock,
) -> None:
    model = create_model()

    asyncio.run(
        model.generate(
            messages=[
                HumanMessage(content="Read README.md."),
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "read_file",
                            "args": {"path": "README.md"},
                            "id": "call-1",
                            "type": "tool_call",
                        }
                    ],
                ),
                ToolMessage(
                    content='{"contents": "Hello"}',
                    tool_call_id="call-1",
                    name="read_file",
                ),
            ],
        )
    )

    contents = sdk_client.aio.models.generate_content.call_args.kwargs["contents"]

    assert len(contents) == 3
    assert contents[1].role == "model"
    assert contents[1].parts[0].function_call.id == "call-1"
    assert contents[2].role == "user"

    function_response = contents[2].parts[0].function_response
    assert function_response.id == "call-1"
    assert function_response.name == "read_file"
    assert function_response.response == {"result": {"contents": "Hello"}}


def test_rejects_tool_result_without_matching_call() -> None:
    with pytest.raises(ValueError, match="no matching assistant tool call"):
        asyncio.run(
            create_model().generate(
                messages=[
                    HumanMessage(content="Hello"),
                    ToolMessage(
                        content="result",
                        tool_call_id="unknown-call",
                    ),
                ]
            )
        )


def test_rejects_duplicate_tool_call_ids() -> None:
    with pytest.raises(ValueError, match="Duplicate tool-call ID"):
        asyncio.run(
            create_model().generate(
                messages=[
                    AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "name": "first",
                                "args": {},
                                "id": "duplicate",
                                "type": "tool_call",
                            },
                            {
                                "name": "second",
                                "args": {},
                                "id": "duplicate",
                                "type": "tool_call",
                            },
                        ],
                    )
                ]
            )
        )


def test_rejects_unresolved_tool_calls() -> None:
    with pytest.raises(ValueError, match="unresolved tool calls"):
        asyncio.run(
            create_model().generate(
                messages=[
                    AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "name": "read_file",
                                "args": {},
                                "id": "call-1",
                                "type": "tool_call",
                            }
                        ],
                    )
                ]
            )
        )


def test_rejects_duplicate_tool_names() -> None:
    with pytest.raises(ValueError, match="Duplicate Gemini tool name"):
        asyncio.run(
            create_model().generate(
                messages=[HumanMessage(content="Hello")],
                tools=[
                    FakeToolDefinition("read_file", "First", {}),
                    FakeToolDefinition("read_file", "Second", {}),
                ],
            )
        )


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

    with pytest.raises(
        RuntimeError,
        match="Gemini generation request failed",
    ) as error:
        asyncio.run(
            create_model().generate(
                messages=[HumanMessage(content="Hello")],
            )
        )

    assert "private-api-key-value" not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__ is True


def test_rejects_response_without_text_or_tool_calls(
    sdk_client: MagicMock,
) -> None:
    sdk_client.aio.models.generate_content.return_value = SimpleNamespace(
        candidates=[SimpleNamespace(content=SimpleNamespace(parts=[]))]
    )

    with pytest.raises(RuntimeError, match="no text or tool calls"):
        asyncio.run(
            create_model().generate(
                messages=[HumanMessage(content="Hello")],
            )
        )


def test_closes_async_client(sdk_client: MagicMock) -> None:
    asyncio.run(create_model().aclose())
    sdk_client.aio.aclose.assert_awaited_once()


def test_closes_sync_client(sdk_client: MagicMock) -> None:
    create_model().close()
    sdk_client.close.assert_called_once()


def test_passes_custom_base_url_to_sdk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MagicMock()
    client.aio.models.generate_content = AsyncMock()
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
