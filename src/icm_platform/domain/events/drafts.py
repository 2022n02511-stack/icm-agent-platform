"""Execution event draft models."""

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, model_validator

from icm_platform.domain.events.models import ExecutionEventType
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


class ExecutionEventDraft(BaseModel):
    """Immutable event proposal awaiting platform sequence assignment."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[EventId]
    execution_id: ValidatedIdentifier[ExecutionId]
    attempt_id: ValidatedIdentifier[ExecutionAttemptId]
    correlation_id: ValidatedIdentifier[CorrelationId] | None = None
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
