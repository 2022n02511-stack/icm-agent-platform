"""Domain model for invocation-specific human approval."""

from enum import StrEnum
from typing import Self

from pydantic import (
    BaseModel,
    ConfigDict,
    TypeAdapter,
    field_validator,
    model_validator,
)

from icm_platform.domain.primitives import (
    ApprovalRequestId,
    ExecutionAttemptId,
    ExecutionId,
    PrincipalId,
    Timestamp,
    ToolId,
    ToolInvocationId,
    ValidatedIdentifier,
)

_TIMESTAMP_ADAPTER = TypeAdapter(Timestamp)


class ToolApprovalStatus(StrEnum):
    """Lifecycle states of a tool approval request."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class ToolApprovalRequest(BaseModel):
    """Approval request bound to one execution-scoped tool invocation."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[ApprovalRequestId]
    invocation_id: ValidatedIdentifier[ToolInvocationId]
    execution_id: ValidatedIdentifier[ExecutionId]
    attempt_id: ValidatedIdentifier[ExecutionAttemptId]
    tool_id: ValidatedIdentifier[ToolId]
    operation: str
    requested_by_principal_id: ValidatedIdentifier[PrincipalId]
    status: ToolApprovalStatus = ToolApprovalStatus.PENDING
    created_at: Timestamp
    expires_at: Timestamp | None = None
    resolved_by_principal_id: ValidatedIdentifier[PrincipalId] | None = None
    resolved_at: Timestamp | None = None

    @field_validator("operation")
    @classmethod
    def normalize_operation(cls, value: str) -> str:
        """Normalize and validate the operation name."""
        value = value.strip()
        if not value:
            raise ValueError("Approval operation must not be empty.")
        return value

    @model_validator(mode="after")
    def validate_lifecycle(self) -> Self:
        """Enforce approval state and self-approval invariants."""
        if self.expires_at is not None and self.expires_at <= self.created_at:
            raise ValueError("Approval expiry must be after creation.")

        if self.status == ToolApprovalStatus.PENDING:
            if (
                self.resolved_by_principal_id is not None
                or self.resolved_at is not None
            ):
                raise ValueError("Pending approval cannot have resolution details.")
            return self

        if self.resolved_at is None:
            raise ValueError("Resolved approval must have a resolution timestamp.")

        if self.resolved_at < self.created_at:
            raise ValueError("Approval cannot resolve before it was created.")

        if self.status in {
            ToolApprovalStatus.APPROVED,
            ToolApprovalStatus.REJECTED,
        }:
            if self.resolved_by_principal_id is None:
                raise ValueError("A human decision must identify its principal.")

            if self.resolved_by_principal_id == self.requested_by_principal_id:
                raise ValueError(
                    "An execution initiator cannot approve their own request."
                )

        elif self.resolved_by_principal_id is not None:
            raise ValueError(
                "Expired or cancelled approval cannot have a human resolver."
            )

        if self.status == ToolApprovalStatus.EXPIRED:
            if self.expires_at is None:
                raise ValueError("Expired approval must have an expiry deadline.")

            if self.resolved_at < self.expires_at:
                raise ValueError("Approval cannot expire before its deadline.")

        if (
            self.status == ToolApprovalStatus.CANCELLED
            and self.expires_at is not None
            and self.resolved_at >= self.expires_at
        ):
            raise ValueError("An expired approval cannot be cancelled.")

        return self

    def approve(self, principal_id: PrincipalId, at: Timestamp) -> Self:
        """Approve this request by a different principal."""
        self._ensure_different_principal(principal_id)
        return self._transition(
            at,
            status=ToolApprovalStatus.APPROVED,
            resolved_by_principal_id=principal_id,
        )

    def reject(self, principal_id: PrincipalId, at: Timestamp) -> Self:
        """Reject this request by a different principal."""
        self._ensure_different_principal(principal_id)
        return self._transition(
            at,
            status=ToolApprovalStatus.REJECTED,
            resolved_by_principal_id=principal_id,
        )

    def expire(self, at: Timestamp) -> Self:
        """Expire a pending request once its deadline has passed."""
        at = _TIMESTAMP_ADAPTER.validate_python(at)

        if self.expires_at is None or at < self.expires_at:
            raise ValueError("Approval request has not reached its expiry.")

        return self._transition(
            at,
            status=ToolApprovalStatus.EXPIRED,
            check_expiry=False,
        )

    def cancel(self, at: Timestamp) -> Self:
        """Cancel a pending request."""
        return self._transition(
            at,
            status=ToolApprovalStatus.CANCELLED,
        )

    def _ensure_different_principal(self, principal_id: PrincipalId) -> None:
        """Prevent the execution initiator from resolving their own request."""
        if principal_id == self.requested_by_principal_id:
            raise ValueError("An execution initiator cannot approve their own request.")

    def _transition(
        self,
        at: Timestamp,
        *,
        status: ToolApprovalStatus,
        resolved_by_principal_id: PrincipalId | None = None,
        check_expiry: bool = True,
    ) -> Self:
        """Create a fully validated terminal state."""
        at = _TIMESTAMP_ADAPTER.validate_python(at)
        self._ensure_pending(at, check_expiry=check_expiry)

        return type(self).model_validate(
            {
                **self.model_dump(),
                "status": status,
                "resolved_by_principal_id": resolved_by_principal_id,
                "resolved_at": at,
            }
        )

    def _ensure_pending(self, at: Timestamp, *, check_expiry: bool = True) -> None:
        """Reject transitions from terminal or already-expired requests."""
        if self.status != ToolApprovalStatus.PENDING:
            raise ValueError("Only pending approval requests can be resolved.")

        if check_expiry and self.expires_at is not None and at >= self.expires_at:
            raise ValueError("Approval request has expired.")
