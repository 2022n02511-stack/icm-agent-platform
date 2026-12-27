"""Google Gemini implementation of the LangGraph model protocol."""

from collections.abc import Mapping
from typing import Any

from google import genai
from google.genai import types

from icm_platform.domain.model_configs import ModelConfigSnapshot
from icm_platform.infrastructure.credentials import CredentialResolver


class GeminiLangGraphModel:
    """Generate text using Google Gemini through the native async SDK."""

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

        config_values["systemInstruction"] = None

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
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        """Generate a text response from Gemini."""
        config = types.GenerateContentConfig(
            **{
                **self._config_values,
                "systemInstruction": system_prompt,
            }
        )

        try:
            response = await self._client.aio.models.generate_content(
                model=self._model_name,
                contents=user_prompt,
                config=config,
            )
        except Exception:
            raise RuntimeError("Gemini generation request failed.") from None

        if response.text is None:
            raise RuntimeError("Gemini returned no text response.")

        return response.text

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
        """Resolve the snapshot's explicit credential reference and create a model."""
        if snapshot.credential_ref is None:
            raise ValueError("Gemini model configuration has no credential reference.")

        api_key = self._credential_resolver.resolve(snapshot.credential_ref)

        return GeminiLangGraphModel(
            model_name=snapshot.model_name,
            api_key=api_key,
            parameters=snapshot.parameters,
            base_url=snapshot.base_url,
        )
