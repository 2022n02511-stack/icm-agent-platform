"""Runtime-independent execution adapter contract models."""

from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.primitives import (
    ExecutionId,
    FrozenObject,
    RuntimeId,
    Timestamp,
    freeze_json,
)


@dataclass(frozen=True, slots=True)
class PreparedExecution:
    """Opaque prepared session owned by a runtime adapter."""

    execution_id: ExecutionId
    runtime_id: RuntimeId
    handle: object


class RuntimeEvent(BaseModel):
    """Normalized event emitted by a runtime adapter."""

    model_config = ConfigDict(frozen=True)

    event_type: ExecutionEventType
    timestamp: Timestamp
    payload: FrozenObject

    @model_validator(mode="before")
    @classmethod
    def freeze_payload(cls, value: object) -> object:
        """Deeply freeze the runtime event payload."""
        if not isinstance(value, Mapping) or "payload" not in value:
            return value

        data = dict(value)

        try:
            payload = freeze_json(data["payload"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid runtime event payload: {exc}") from exc

        if not isinstance(payload, FrozenObject):
            raise ValueError("Runtime event payload must be a JSON object.")

        data["payload"] = payload
        return data


class RuntimeFailure(BaseModel):
    """Sanitized, structured failure reported by a runtime adapter."""

    model_config = ConfigDict(frozen=True)

    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    retryable: bool = False
    details: FrozenObject = Field(default_factory=lambda: FrozenObject(()))

    @field_validator("code", "message")
    @classmethod
    def normalize_required_strings(cls, value: str) -> str:
        """Trim required strings and reject blank values."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("Value must not be empty.")
        return normalized

    @model_validator(mode="before")
    @classmethod
    def freeze_details(cls, value: object) -> object:
        """Deeply freeze structured failure details."""
        if not isinstance(value, Mapping) or "details" not in value:
            return value

        data = dict(value)

        try:
            details = freeze_json(data["details"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid runtime failure details: {exc}") from exc

        if not isinstance(details, FrozenObject):
            raise ValueError("Runtime failure details must be a JSON object.")

        data["details"] = details
        return data


class ValidationResult(BaseModel):
    """Outcome of validating an invocation before runtime preparation."""

    model_config = ConfigDict(frozen=True)

    valid: bool
    failure: RuntimeFailure | None = None

    @model_validator(mode="after")
    def validate_outcome(self) -> "ValidationResult":
        """Require a failure exactly when validation is unsuccessful."""
        if self.valid == (self.failure is not None):
            raise ValueError(
                "A validation failure must be provided exactly when valid is false."
            )
        return self
