"""Workspace-scoped tool approver designations."""

from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

from icm_platform.domain.primitives import (
    PrincipalId,
    Timestamp,
    ValidatedIdentifier,
    WorkspaceId,
)


class ToolApproverDesignation(BaseModel):
    """Designation granting a human principal approval authority in a workspace."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    workspace_id: ValidatedIdentifier[WorkspaceId]
    principal_id: ValidatedIdentifier[PrincipalId]
    designated_by_principal_id: ValidatedIdentifier[PrincipalId]
    designated_at: Timestamp
    revoked_at: Timestamp | None = None
    revoked_by_principal_id: ValidatedIdentifier[PrincipalId] | None = None

    @model_validator(mode="after")
    def validate_lifecycle(self) -> Self:
        """Keep revocation metadata internally consistent."""
        if (self.revoked_at is None) != (self.revoked_by_principal_id is None):
            raise ValueError("Revocation timestamp and principal must be set together.")

        if self.revoked_at is not None and self.revoked_at < self.designated_at:
            raise ValueError("Designation cannot be revoked before it was created.")

        return self

    def revoke(
        self,
        principal_id: PrincipalId,
        at: Timestamp,
    ) -> Self:
        """Return a revoked designation without modifying its history."""
        if self.revoked_at is not None:
            raise ValueError("Tool approver designation is already revoked.")

        if at < self.designated_at:
            raise ValueError("Designation cannot be revoked before it was created.")

        return self.model_copy(
            update={
                "revoked_at": at,
                "revoked_by_principal_id": principal_id,
            }
        )
