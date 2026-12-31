"""Domain model for encrypted tool invocation snapshot metadata."""

from pydantic import BaseModel, ConfigDict, Field

from icm_platform.domain.primitives import (
    ExecutionAttemptId,
    ExecutionId,
    Timestamp,
    ToolInvocationId,
    ValidatedIdentifier,
)


class ToolInvocationSnapshot(BaseModel):
    """Reference and encryption metadata for one exact tool invocation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    invocation_id: ValidatedIdentifier[ToolInvocationId]
    execution_id: ValidatedIdentifier[ExecutionId]
    attempt_id: ValidatedIdentifier[ExecutionAttemptId]
    storage_ref: str = Field(min_length=1)
    encryption_key_ref: str = Field(min_length=1)
    format_version: int = Field(gt=0)
    created_at: Timestamp
