"""Immutable execution policy domain model."""

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field, model_validator

from icm_platform.domain.primitives import FrozenObject, freeze_json


class ExecutionPolicy(BaseModel):
    """Immutable policy governing an execution."""

    model_config = ConfigDict(frozen=True)

    timeout_seconds: int | None = Field(default=None, gt=0)
    max_retries: int = Field(default=0, ge=0)
    retry_delay_seconds: float = Field(default=0.0, ge=0)
    max_tool_calls: int | None = Field(default=None, ge=0)
    resource_limits: FrozenObject = Field(default_factory=lambda: FrozenObject(()))
    metadata: FrozenObject = Field(default_factory=lambda: FrozenObject(()))
    approval_timeout_seconds: int = Field(default=3600, gt=0)

    @model_validator(mode="before")
    @classmethod
    def freeze_json_fields(cls, value: object) -> object:
        """Deeply freeze resource limits and metadata."""
        if not isinstance(value, Mapping):
            return value

        data = dict(value)

        for field_name in ("resource_limits", "metadata"):
            if field_name not in data:
                continue

            try:
                frozen = freeze_json(data[field_name])
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Invalid execution policy {field_name}: {exc}"
                ) from exc

            if not isinstance(frozen, FrozenObject):
                raise ValueError(
                    f"Execution policy {field_name} must be a JSON object."
                )

            data[field_name] = frozen

        return data
