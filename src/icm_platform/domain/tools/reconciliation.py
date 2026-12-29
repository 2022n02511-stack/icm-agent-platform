"""Domain model for explicit tool invocation reconciliation."""

from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

from icm_platform.domain.primitives import (
    Timestamp,
    ToolInvocationId,
    ValidatedIdentifier,
)
from icm_platform.domain.tools.reservations import ToolInvocationStatus


class ToolInvocationReconciliation(BaseModel):
    """Record an externally confirmed outcome for an unresolved invocation."""

    model_config = ConfigDict(frozen=True)

    reservation_id: ValidatedIdentifier[ToolInvocationId]
    status: ToolInvocationStatus
    reconciled_at: Timestamp

    @model_validator(mode="after")
    def validate_terminal_status(self) -> Self:
        """Require a confirmed terminal invocation outcome."""
        if self.status == ToolInvocationStatus.RESERVED:
            raise ValueError("Reconciliation requires a terminal invocation status.")
        return self
