"""Tests for model configuration domain models."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.model_configs import (
    ModelConfigSnapshot,
    ModelProvider,
    ProviderStatus,
)
from icm_platform.domain.primitives import (
    FrozenObject,
    ModelConfigSnapshotId,
    ProviderId,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def make_provider(**overrides: object) -> ModelProvider:
    data: dict[str, object] = {
        "id": ProviderId("provider-1"),
        "name": "Groq",
        "created_at": NOW,
    }
    data.update(overrides)
    return ModelProvider(**data)


def make_snapshot(**overrides: object) -> ModelConfigSnapshot:
    data: dict[str, object] = {
        "id": ModelConfigSnapshotId("model-config-1"),
        "provider_id": ProviderId("provider-1"),
        "model_name": "openai/gpt-oss-20b",
        "created_at": NOW,
    }
    data.update(overrides)
    return ModelConfigSnapshot(**data)


# Provider tests


def test_provider_identity_and_defaults() -> None:
    provider = make_provider()

    assert provider.id == "provider-1"
    assert provider.name == "Groq"
    assert provider.status == ProviderStatus.ACTIVE


def test_provider_accepts_archived_status() -> None:
    provider = make_provider(status=ProviderStatus.ARCHIVED)

    assert provider.status == ProviderStatus.ARCHIVED


@pytest.mark.parametrize("name", ["", " ", "   "])
def test_provider_rejects_empty_name(name: str) -> None:
    with pytest.raises(ValidationError):
        make_provider(name=name)


def test_provider_normalizes_name() -> None:
    provider = make_provider(name="  Anthropic  ")

    assert provider.name == "Anthropic"


def test_provider_is_immutable() -> None:
    provider = make_provider()

    with pytest.raises(ValidationError):
        provider.status = ProviderStatus.ARCHIVED  # type: ignore[misc]


# Model configuration snapshot tests


def test_snapshot_identity_and_defaults() -> None:
    snapshot = make_snapshot()

    assert snapshot.id == "model-config-1"
    assert snapshot.provider_id == "provider-1"
    assert snapshot.model_name == "openai/gpt-oss-20b"
    assert snapshot.parameters == FrozenObject(())
    assert snapshot.credential_ref is None
    assert snapshot.base_url is None


def test_snapshot_accepts_configuration() -> None:
    snapshot = make_snapshot(
        parameters={
            "temperature": 0.2,
            "max_tokens": 1024,
            "options": {"top_p": 0.9},
        },
        credential_ref="secret://providers/groq",
        base_url="https://api.groq.com/openai/v1",
    )

    assert snapshot.parameters["temperature"] == 0.2
    assert snapshot.parameters["max_tokens"] == 1024
    assert snapshot.parameters["options"]["top_p"] == 0.9
    assert snapshot.credential_ref == "secret://providers/groq"
    assert snapshot.base_url == "https://api.groq.com/openai/v1"


def test_snapshot_deeply_freezes_parameters() -> None:
    parameters = {
        "generation": {"temperature": 0.2},
        "stop": ["END"],
    }

    snapshot = make_snapshot(parameters=parameters)

    assert snapshot.parameters["generation"]["temperature"] == 0.2
    assert snapshot.parameters["stop"] == ("END",)

    parameters["generation"]["temperature"] = 0.9
    parameters["stop"].append("STOP")

    assert snapshot.parameters["generation"]["temperature"] == 0.2
    assert snapshot.parameters["stop"] == ("END",)


@pytest.mark.parametrize("parameters", [[], "invalid", 123])
def test_snapshot_rejects_non_object_parameters(parameters: object) -> None:
    with pytest.raises(ValidationError):
        make_snapshot(parameters=parameters)


def test_snapshot_rejects_unsupported_parameter_values() -> None:
    with pytest.raises(ValidationError):
        make_snapshot(parameters={"invalid": object()})


@pytest.mark.parametrize("model_name", ["", " ", "   "])
def test_snapshot_rejects_empty_model_name(model_name: str) -> None:
    with pytest.raises(ValidationError):
        make_snapshot(model_name=model_name)


def test_snapshot_normalizes_model_name() -> None:
    snapshot = make_snapshot(model_name="  gemini-3.1-flash-lite  ")

    assert snapshot.model_name == "gemini-3.1-flash-lite"


@pytest.mark.parametrize("field", ["credential_ref", "base_url"])
@pytest.mark.parametrize("value", ["", " ", "   "])
def test_snapshot_rejects_empty_optional_strings(
    field: str,
    value: str,
) -> None:
    with pytest.raises(ValidationError):
        make_snapshot(**{field: value})


def test_snapshot_normalizes_optional_strings() -> None:
    snapshot = make_snapshot(
        credential_ref="  secret://providers/groq  ",
        base_url="  https://api.groq.com/openai/v1  ",
    )

    assert snapshot.credential_ref == "secret://providers/groq"
    assert snapshot.base_url == "https://api.groq.com/openai/v1"


def test_snapshot_is_immutable() -> None:
    snapshot = make_snapshot()

    with pytest.raises(ValidationError):
        snapshot.model_name = "different-model"  # type: ignore[misc]
