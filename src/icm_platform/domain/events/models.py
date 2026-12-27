"""Immutable execution event models."""

from collections.abc import Mapping
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from icm_platform.domain.primitives import (
    CorrelationId,
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    FrozenObject,
    Timestamp,
    ValidatedIdentifier,
    freeze_json,
)


class ExecutionEventType(StrEnum):
    """Platform-level execution event classifications."""

    ATTEMPT_STARTED = "attempt_started"
    OUTPUT = "output"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    CHECKPOINT_CREATED = "checkpoint_created"
    HUMAN_APPROVAL_REQUESTED = "human_approval_requested"
    HUMAN_APPROVAL_RESOLVED = "human_approval_resolved"
    ARTIFACT_CREATED = "artifact_created"
    ATTEMPT_SUCCEEDED = "attempt_succeeded"
    ATTEMPT_FAILED = "attempt_failed"
    ATTEMPT_CANCELLED = "attempt_cancelled"
    ATTEMPT_INTERRUPTED = "attempt_interrupted"


class ExecutionEvent(BaseModel):
    """Immutable, ordered event emitted during an execution attempt."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[EventId]
    execution_id: ValidatedIdentifier[ExecutionId]
    attempt_id: ValidatedIdentifier[ExecutionAttemptId]
    correlation_id: ValidatedIdentifier[CorrelationId] | None = None
    sequence: int = Field(gt=0)
    event_type: ExecutionEventType
    timestamp: Timestamp
    payload: FrozenObject

    @model_validator(mode="before")
    @classmethod
    def freeze_payload(cls, value: object) -> object:
        """Deeply freeze the event payload."""
        if not isinstance(value, Mapping) or "payload" not in value:
            return value

        data = dict(value)

        try:
            payload = freeze_json(data["payload"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid event payload: {exc}") from exc

        if not isinstance(payload, FrozenObject):
            raise ValueError("Event payload must be a JSON object.")

        data["payload"] = payload
        return data
