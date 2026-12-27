"""Immutable checkpoint domain models."""

from collections.abc import Mapping

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from icm_platform.domain.primitives import (
    CheckpointId,
    ExecutionAttemptId,
    ExecutionId,
    FrozenObject,
    RuntimeId,
    Timestamp,
    ValidatedIdentifier,
    freeze_json,
)


class Checkpoint(BaseModel):
    """Opaque runtime-owned recovery state."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[CheckpointId]
    execution_id: ValidatedIdentifier[ExecutionId]
    attempt_id: ValidatedIdentifier[ExecutionAttemptId]
    runtime_id: ValidatedIdentifier[RuntimeId]
    created_at: Timestamp
    storage_ref: str = Field(min_length=1)
    content_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    metadata: FrozenObject = Field(default_factory=lambda: FrozenObject(()))

    @field_validator("storage_ref")
    @classmethod
    def normalize_storage_ref(cls, value: str) -> str:
        """Trim and reject empty storage references."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("Storage reference must not be empty.")
        return normalized

    @model_validator(mode="before")
    @classmethod
    def freeze_metadata(cls, value: object) -> object:
        """Deeply freeze checkpoint metadata."""
        if not isinstance(value, Mapping) or "metadata" not in value:
            return value

        data = dict(value)

        try:
            metadata = freeze_json(data["metadata"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid checkpoint metadata: {exc}") from exc

        if not isinstance(metadata, FrozenObject):
            raise ValueError("Checkpoint metadata must be a JSON object.")

        data["metadata"] = metadata
        return data
