"""Domain model for execution-scoped tool invocation reservations."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from icm_platform.domain.primitives import (
    CorrelationId,
    ExecutionAttemptId,
    ExecutionId,
    ToolInvocationId,
    ValidatedIdentifier,
)


class ToolInvocationStatus(StrEnum):
    RESERVED = "reserved"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    NOT_EXECUTED = "not_executed"


class ToolInvocationReservation(BaseModel):
    """Track one tool invocation across its dispatch lifecycle."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[ToolInvocationId]
    execution_id: ValidatedIdentifier[ExecutionId]
    attempt_id: ValidatedIdentifier[ExecutionAttemptId]
    correlation_id: ValidatedIdentifier[CorrelationId]
    status: ToolInvocationStatus
