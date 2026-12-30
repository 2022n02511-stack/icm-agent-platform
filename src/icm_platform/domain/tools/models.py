"""Immutable tool definitions, grants, and invocation models."""

from collections.abc import Mapping

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from icm_platform.domain.primitives import (
    ExecutionId,
    FrozenObject,
    ToolId,
    ValidatedIdentifier,
    freeze_json,
)


class ToolDefinition(BaseModel):
    """Platform-registered definition of an executable tool."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[ToolId]
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    operations: tuple[str, ...]
    approval_required_operations: tuple[str, ...] = ()

    @field_validator("name", "description")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Tool text fields must not be empty.")
        return normalized

    @field_validator("operations")
    @classmethod
    def validate_operations(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        normalized = tuple(operation.strip() for operation in value)

        if not normalized or any(not operation for operation in normalized):
            raise ValueError("Tool operations must not be empty.")

        if len(normalized) != len(set(normalized)):
            raise ValueError("Tool operations must be unique.")

        return normalized

    @field_validator("approval_required_operations")
    @classmethod
    def validate_approval_required_operations(
        cls,
        value: tuple[str, ...],
        info: ValidationInfo,
    ) -> tuple[str, ...]:
        normalized = tuple(operation.strip() for operation in value)

        if any(not operation for operation in normalized):
            raise ValueError("Approval-required operations must not be empty.")

        if len(normalized) != len(set(normalized)):
            raise ValueError("Approval-required operations must be unique.")

        operations = info.data.get("operations", ())
        if not set(normalized).issubset(operations):
            raise ValueError(
                "Approval-required operations must be supported by the tool."
            )

        return normalized


class ToolGrant(BaseModel):
    """Operations an agent revision is permitted to request for a tool."""

    model_config = ConfigDict(frozen=True)

    tool_id: ValidatedIdentifier[ToolId]
    allowed_operations: tuple[str, ...]

    @field_validator("allowed_operations")
    @classmethod
    def validate_allowed_operations(
        cls,
        value: tuple[str, ...],
    ) -> tuple[str, ...]:
        normalized = tuple(operation.strip() for operation in value)

        if not normalized or any(not operation for operation in normalized):
            raise ValueError("Granted operations must not be empty.")

        if len(normalized) != len(set(normalized)):
            raise ValueError("Granted operations must be unique.")

        return normalized


class ToolInvocation(BaseModel):
    """Immutable request to invoke one operation on a registered tool."""

    model_config = ConfigDict(frozen=True)

    execution_id: ValidatedIdentifier[ExecutionId]
    tool_id: ValidatedIdentifier[ToolId]
    operation: str = Field(min_length=1)
    arguments: FrozenObject = Field(default_factory=lambda: FrozenObject(()))

    @field_validator("operation")
    @classmethod
    def normalize_operation(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Tool operation must not be empty.")
        return normalized

    @model_validator(mode="before")
    @classmethod
    def freeze_arguments(cls, value: object) -> object:
        if not isinstance(value, Mapping) or "arguments" not in value:
            return value

        data = dict(value)

        try:
            arguments = freeze_json(data["arguments"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid tool arguments: {exc}") from exc

        if not isinstance(arguments, FrozenObject):
            raise ValueError("Tool arguments must be a JSON object.")

        data["arguments"] = arguments
        return data
