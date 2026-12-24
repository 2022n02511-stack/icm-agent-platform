"""Workspace identity, membership, and snapshot models."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from icm_platform.domain.primitives import (
    AgentId,
    Timestamp,
    WorkspaceId,
    WorkspaceSnapshotId,
)


class WorkspaceStatus(StrEnum):
    """Lifecycle status of a workspace."""

    ACTIVE = "active"
    ARCHIVED = "archived"


class WorkspaceRole(StrEnum):
    """Permission level granted to an agent in a workspace."""

    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"


class Workspace(BaseModel):
    """Stable identity of a shared workspace."""

    model_config = ConfigDict(frozen=True)

    id: WorkspaceId
    created_at: Timestamp
    status: WorkspaceStatus = WorkspaceStatus.ACTIVE


class WorkspaceMembership(BaseModel):
    """An agent's membership and permission level in a workspace."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(min_length=1)
    workspace_id: WorkspaceId
    agent_id: AgentId
    role: WorkspaceRole
    created_at: Timestamp
    updated_at: Timestamp

    @field_validator("id")
    @classmethod
    def normalize_id(cls, value: str) -> str:
        """Reject identifiers that are empty after trimming whitespace."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("Membership ID must not be empty.")
        return normalized


class WorkspaceSnapshot(BaseModel):
    """Immutable reference to an exact workspace state."""

    model_config = ConfigDict(frozen=True)

    id: WorkspaceSnapshotId
    workspace_id: WorkspaceId
    version: int = Field(gt=0)
    content_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    created_at: Timestamp
    created_by: AgentId | None = None
