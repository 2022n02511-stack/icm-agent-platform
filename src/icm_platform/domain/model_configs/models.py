"""Immutable model configuration domain models."""

from collections.abc import Mapping
from enum import StrEnum

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from icm_platform.domain.primitives import (
    FrozenObject,
    ModelConfigSnapshotId,
    ProviderId,
    Timestamp,
    ValidatedIdentifier,
    freeze_json,
)


class ProviderStatus(StrEnum):
    """Lifecycle status of a model provider."""

    ACTIVE = "active"
    ARCHIVED = "archived"


class ModelProvider(BaseModel):
    """Stable identity of a registered model provider."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[ProviderId]
    name: str = Field(min_length=1)
    created_at: Timestamp
    status: ProviderStatus = ProviderStatus.ACTIVE

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        """Trim the provider name and reject empty values."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("Provider name must not be empty.")
        return normalized


class ModelConfigSnapshot(BaseModel):
    """Immutable snapshot of a provider and model configuration."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[ModelConfigSnapshotId]
    provider_id: ValidatedIdentifier[ProviderId]
    model_name: str = Field(min_length=1)
    parameters: FrozenObject = Field(default_factory=lambda: FrozenObject(()))
    credential_ref: str | None = None
    base_url: str | None = None
    created_at: Timestamp

    @field_validator("model_name")
    @classmethod
    def normalize_model_name(cls, value: str) -> str:
        """Trim the model name and reject empty values."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("Model name must not be empty.")
        return normalized

    @field_validator("credential_ref", "base_url")
    @classmethod
    def normalize_optional_strings(cls, value: str | None) -> str | None:
        """Trim optional references and endpoints, rejecting empty values."""
        if value is None:
            return None

        normalized = value.strip()
        if not normalized:
            raise ValueError("Optional string must not be empty.")
        return normalized

    @model_validator(mode="before")
    @classmethod
    def freeze_parameters(cls, value: object) -> object:
        """Deeply freeze model generation parameters."""
        if not isinstance(value, Mapping) or "parameters" not in value:
            return value

        data = dict(value)

        try:
            parameters = freeze_json(data["parameters"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid model parameters: {exc}") from exc

        if not isinstance(parameters, FrozenObject):
            raise ValueError("Model parameters must be a JSON object.")

        data["parameters"] = parameters
        return data
