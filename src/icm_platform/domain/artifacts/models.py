"""Immutable artifact domain models."""

from collections.abc import Mapping

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from icm_platform.domain.primitives import (
    ArtifactId,
    ExecutionAttemptId,
    ExecutionId,
    FrozenObject,
    Timestamp,
    ValidatedIdentifier,
    freeze_json,
)


class Artifact(BaseModel):
    """Immutable record of an artifact produced by an execution attempt."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[ArtifactId]
    execution_id: ValidatedIdentifier[ExecutionId]
    attempt_id: ValidatedIdentifier[ExecutionAttemptId]
    name: str = Field(min_length=1)
    media_type: str = Field(min_length=1)
    content_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(ge=0)
    storage_ref: str = Field(min_length=1)
    created_at: Timestamp
    supersedes_artifact_id: ValidatedIdentifier[ArtifactId] | None = None
    metadata: FrozenObject = Field(default_factory=lambda: FrozenObject(()))

    @field_validator("name", "media_type", "storage_ref")
    @classmethod
    def normalize_required_strings(cls, value: str) -> str:
        """Trim required strings and reject empty values."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("Value must not be empty.")
        return normalized

    @field_validator("media_type")
    @classmethod
    def normalize_media_type(cls, value: str) -> str:
        """Normalize the media type to lowercase."""
        return value.lower()

    @model_validator(mode="before")
    @classmethod
    def freeze_metadata(cls, value: object) -> object:
        """Deeply freeze artifact metadata."""
        if not isinstance(value, Mapping) or "metadata" not in value:
            return value

        data = dict(value)

        try:
            metadata = freeze_json(data["metadata"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid artifact metadata: {exc}") from exc

        if not isinstance(metadata, FrozenObject):
            raise ValueError("Artifact metadata must be a JSON object.")

        data["metadata"] = metadata
        return data
