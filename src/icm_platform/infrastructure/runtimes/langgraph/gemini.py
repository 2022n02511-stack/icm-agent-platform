"""Google Gemini implementation of the LangGraph model protocol."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from google import genai
from google.genai import types
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

from icm_platform.domain.model_configs import ModelConfigSnapshot
from icm_platform.infrastructure.credentials import CredentialResolver
from icm_platform.infrastructure.runtimes.langgraph.model import (
    ModelToolDefinition,
)


class GeminiLangGraphModel:
    """Generate responses using Google Gemini through the native async SDK."""

    _PARAMETER_MAP = {
        "temperature": "temperature",
        "top_p": "topP",
        "top_k": "topK",
        "max_tokens": "maxOutputTokens",
        "stop_sequences": "stopSequences",
    }

    def __init__(
        self,
        *,
        model_name: str,
        api_key: str,
        parameters: Mapping[str, Any],
        base_url: str | None = None,
    ) -> None:
        if not model_name.strip():
            raise ValueError("Gemini model name must not be empty.")
        if not api_key.strip():
            raise ValueError("Gemini API key must not be empty.")

        config_values: dict[str, Any] = {}

        for name, value in parameters.items():
            sdk_name = self._PARAMETER_MAP.get(name)
            if sdk_name is None:
                raise ValueError(f"Unsupported Gemini parameter: {name}")
            config_values[sdk_name] = value

        http_options = (
            types.HttpOptions(base_url=base_url) if base_url is not None else None
        )

        self._model_name = model_name
        try:
            self._client = genai.Client(
                api_key=api_key,
                http_options=http_options,
            )
        except Exception:
            raise RuntimeError("Gemini client initialization failed.") from None

        self._config_values = config_values

    async def generate(
        self,
        *,
        messages: Sequence[BaseMessage],
        tools: Sequence[ModelToolDefinition] = (),
    ) -> AIMessage:
        """Generate an assistant response from conversation history."""
        system_instruction, contents = self._convert_messages(messages)
        declarations = self._convert_tools(tools)

        config_values = {
            **self._config_values,
            "system_instruction": system_instruction or None,
            "automatic_function_calling": (
                types.AutomaticFunctionCallingConfig(disable=True)
            ),
        }

        if declarations:
            config_values["tools"] = [types.Tool(function_declarations=declarations)]

        config = types.GenerateContentConfig(**config_values)

        try:
            response = await self._client.aio.models.generate_content(
                model=self._model_name,
                contents=contents,
                config=config,
            )
        except Exception:
            raise RuntimeError("Gemini generation request failed.") from None

        return self._convert_response(response)

    @staticmethod
    def _convert_messages(
        messages: Sequence[BaseMessage],
    ) -> tuple[str, list[types.Content]]:
        """Translate LangChain messages into Gemini conversation content."""
        system_sections: list[str] = []
        contents: list[types.Content] = []
        known_tool_calls: dict[str, str] = {}

        for message in messages:
            if isinstance(message, SystemMessage):
                if not isinstance(message.content, str):
                    raise ValueError("Gemini system messages must contain text.")
                system_sections.append(message.content)
                continue

            if isinstance(message, HumanMessage):
                if not isinstance(message.content, str):
                    raise ValueError("Gemini human messages must contain text.")

                contents.append(
                    types.Content(
                        role="user",
                        parts=[types.Part(text=message.content)],
                    )
                )
                continue

            if isinstance(message, AIMessage):
                parts: list[types.Part] = []

                if isinstance(message.content, str) and message.content:
                    parts.append(types.Part(text=message.content))
                elif message.content and not isinstance(message.content, str):
                    raise ValueError(
                        "Gemini assistant messages must contain text content."
                    )

                for tool_call in message.tool_calls:
                    call_id = tool_call.get("id")
                    name = tool_call.get("name")
                    arguments = tool_call.get("args")

                    if not isinstance(call_id, str) or not call_id:
                        raise ValueError("Gemini tool calls require a non-empty ID.")

                    if not isinstance(name, str) or not name:
                        raise ValueError("Gemini tool calls require a name.")

                    if not isinstance(arguments, dict):
                        raise ValueError("Gemini tool-call arguments must be objects.")

                    if call_id in known_tool_calls:
                        raise ValueError(f"Duplicate tool-call ID: {call_id}")

                    known_tool_calls[call_id] = name

                    parts.append(
                        types.Part(
                            function_call=types.FunctionCall(
                                id=call_id,
                                name=name,
                                args=arguments,
                            )
                        )
                    )

                if parts:
                    contents.append(types.Content(role="model", parts=parts))
                continue

            if isinstance(message, ToolMessage):
                call_id = message.tool_call_id

                if not call_id or call_id not in known_tool_calls:
                    raise ValueError(
                        "Gemini tool result has no matching assistant tool call."
                    )

                name = known_tool_calls.pop(call_id)

                if message.name is not None and message.name != name:
                    raise ValueError(
                        "Gemini tool result name does not match its tool call."
                    )

                if isinstance(message.content, str):
                    try:
                        result = json.loads(message.content)
                    except json.JSONDecodeError:
                        result = message.content
                else:
                    result = message.content

                contents.append(
                    types.Content(
                        role="user",
                        parts=[
                            types.Part(
                                function_response=types.FunctionResponse(
                                    id=call_id,
                                    name=name,
                                    response={"result": result},
                                )
                            )
                        ],
                    )
                )
                continue

            raise ValueError(
                f"Unsupported LangChain message type: {type(message).__name__}"
            )

        if known_tool_calls:
            raise ValueError(
                "Conversation contains unresolved tool calls: "
                + ", ".join(sorted(known_tool_calls))
            )

        return "\n\n".join(system_sections), contents

    @staticmethod
    def _convert_tools(
        tools: Sequence[ModelToolDefinition],
    ) -> list[types.FunctionDeclaration]:
        """Translate authorized operation definitions into Gemini declarations."""
        declarations: list[types.FunctionDeclaration] = []
        names: set[str] = set()

        for tool in tools:
            if not tool.name.strip():
                raise ValueError("Gemini tool names must not be empty.")

            if tool.name in names:
                raise ValueError(f"Duplicate Gemini tool name: {tool.name}")

            if not isinstance(tool.parameters, dict):
                raise ValueError(
                    f"Parameters for Gemini tool {tool.name!r} must be an object."
                )

            names.add(tool.name)

            declarations.append(
                types.FunctionDeclaration(
                    name=tool.name,
                    description=tool.description,
                    parameters_json_schema=tool.parameters,
                )
            )

        return declarations

    @staticmethod
    def _convert_response(response: Any) -> AIMessage:
        """Translate Gemini response parts into a LangChain assistant message."""
        candidates = response.candidates

        if not candidates:
            raise RuntimeError("Gemini returned no response candidates.")

        candidate_content = candidates[0].content

        if candidate_content is None:
            raise RuntimeError("Gemini returned no response content.")

        text_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        seen_ids: set[str] = set()

        for part in candidate_content.parts or []:
            if part.text is not None:
                text_parts.append(part.text)

            function_call = part.function_call

            if function_call is None:
                continue

            if not function_call.name:
                raise RuntimeError("Gemini returned a tool call without a name.")

            if not function_call.id:
                raise RuntimeError("Gemini returned a tool call without an ID.")

            if function_call.id in seen_ids:
                raise RuntimeError("Gemini returned duplicate tool-call IDs.")

            if function_call.args is None:
                arguments: dict[str, Any] = {}
            elif isinstance(function_call.args, dict):
                arguments = function_call.args
            else:
                raise RuntimeError("Gemini returned invalid tool-call arguments.")

            seen_ids.add(function_call.id)

            tool_calls.append(
                {
                    "name": function_call.name,
                    "args": arguments,
                    "id": function_call.id,
                    "type": "tool_call",
                }
            )

        if not text_parts and not tool_calls:
            raise RuntimeError("Gemini returned no text or tool calls.")

        return AIMessage(
            content="".join(text_parts),
            tool_calls=tool_calls,
        )

    async def aclose(self) -> None:
        """Close the asynchronous SDK client."""
        await self._client.aio.aclose()

    def close(self) -> None:
        """Close the synchronous SDK client."""
        self._client.close()


class GeminiLangGraphModelFactory:
    """Create Gemini models from immutable model configuration snapshots."""

    def __init__(self, credential_resolver: CredentialResolver) -> None:
        self._credential_resolver = credential_resolver

    def create(self, snapshot: ModelConfigSnapshot) -> GeminiLangGraphModel:
        """Resolve the snapshot's credential reference and create a model."""
        if snapshot.credential_ref is None:
            raise ValueError("Gemini model configuration has no credential reference.")

        api_key = self._credential_resolver.resolve(snapshot.credential_ref)

        return GeminiLangGraphModel(
            model_name=snapshot.model_name,
            api_key=api_key,
            parameters=snapshot.parameters,
            base_url=snapshot.base_url,
        )
