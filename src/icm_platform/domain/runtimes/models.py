"""Immutable runtime domain models."""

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
    RuntimeId,
    RuntimeRevisionId,
    Timestamp,
    ValidatedIdentifier,
    freeze_json,
)


class RuntimeStatus(StrEnum):
    """Lifecycle status of a runtime."""

    ACTIVE = "active"
    ARCHIVED = "archived"


class Runtime(BaseModel):
    """Stable identity of a registered runtime."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[RuntimeId]
    created_at: Timestamp
    current_revision_id: ValidatedIdentifier[RuntimeRevisionId] | None = None
    status: RuntimeStatus = RuntimeStatus.ACTIVE


class RuntimeRevision(BaseModel):
    """Immutable version of a runtime adapter configuration."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[RuntimeRevisionId]
    runtime_id: ValidatedIdentifier[RuntimeId]
    revision_number: int = Field(gt=0)
    adapter_name: str = Field(min_length=1)
    adapter_version: str = Field(min_length=1)
    configuration: FrozenObject = Field(default_factory=lambda: FrozenObject(()))
    created_at: Timestamp

    @field_validator("adapter_name", "adapter_version")
    @classmethod
    def normalize_required_strings(cls, value: str) -> str:
        """Trim required strings and reject empty values."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("Value must not be empty.")
        return normalized

    @model_validator(mode="before")
    @classmethod
    def freeze_configuration(cls, value: object) -> object:
        """Deeply freeze runtime configuration."""
        if not isinstance(value, Mapping) or "configuration" not in value:
            return value

        data = dict(value)

        try:
            configuration = freeze_json(data["configuration"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid runtime configuration: {exc}") from exc

        if not isinstance(configuration, FrozenObject):
            raise ValueError("Runtime configuration must be a JSON object.")

        data["configuration"] = configuration
        return data


class RuntimeCapabilities(BaseModel):
    """Immutable snapshot of runtime adapter capabilities."""

    model_config = ConfigDict(frozen=True)

    runtime_id: ValidatedIdentifier[RuntimeId]
    adapter_version: str = Field(min_length=1)
    runtime_version: str | None = None
    streaming: bool = False
    cancellation: bool = False
    checkpointing: bool = False
    recovery: bool = False
    human_approval: bool = False
    supported_features: frozenset[str] = Field(default_factory=frozenset)

    @field_validator("adapter_version", "runtime_version")
    @classmethod
    def normalize_versions(cls, value: str | None) -> str | None:
        """Trim version strings and reject empty values."""
        if value is None:
            return None

        normalized = value.strip()
        if not normalized:
            raise ValueError("Version must not be empty.")
        return normalized

    @field_validator("supported_features")
    @classmethod
    def normalize_features(cls, value: frozenset[str]) -> frozenset[str]:
        """Normalize feature names and reject empty entries."""
        normalized = frozenset(feature.strip() for feature in value)
        if any(not feature for feature in normalized):
            raise ValueError("Supported feature names must not be empty.")
        return normalized
