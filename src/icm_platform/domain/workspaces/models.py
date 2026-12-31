"""Workspace identity, membership, and snapshot models."""

from enum import StrEnum
from pathlib import PurePosixPath
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from icm_platform.domain.primitives import (
    AgentId,
    HumanWorkspaceMembershipId,
    PrincipalId,
    Timestamp,
    ValidatedIdentifier,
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


class HumanWorkspaceRole(StrEnum):
    """Permission level granted to a human in a workspace."""

    OWNER = "owner"
    ADMIN = "admin"
    EDITOR = "editor"
    VIEWER = "viewer"


class HumanWorkspaceMembershipStatus(StrEnum):
    """Lifecycle status of a human workspace membership."""

    ACTIVE = "active"
    REVOKED = "revoked"


class HumanWorkspaceMembership(BaseModel):
    """A human principal's membership and permission level in a workspace."""

    model_config = ConfigDict(frozen=True)

    id: HumanWorkspaceMembershipId
    workspace_id: ValidatedIdentifier[WorkspaceId]
    principal_id: ValidatedIdentifier[PrincipalId]
    role: HumanWorkspaceRole
    status: HumanWorkspaceMembershipStatus = HumanWorkspaceMembershipStatus.ACTIVE
    created_at: Timestamp
    updated_at: Timestamp

    @field_validator("id")
    @classmethod
    def normalize_id(cls, value: str) -> str:
        """Reject identifiers that are empty after trimming whitespace."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("Human membership ID must not be empty.")
        return normalized


class Workspace(BaseModel):
    """Stable identity of a shared workspace."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[WorkspaceId]
    founding_owner_principal_id: ValidatedIdentifier[PrincipalId]
    created_at: Timestamp
    status: WorkspaceStatus = WorkspaceStatus.ACTIVE


class WorkspaceMembership(BaseModel):
    """An agent's membership and permission level in a workspace."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(min_length=1)
    workspace_id: ValidatedIdentifier[WorkspaceId]
    agent_id: ValidatedIdentifier[AgentId]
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


class WorkspaceSnapshotFile(BaseModel):
    """Immutable manifest entry for one captured workspace file."""

    model_config = ConfigDict(frozen=True)

    path: str = Field(min_length=1)
    content_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(ge=0)
    storage_ref: str = Field(min_length=1)

    @field_validator("path")
    @classmethod
    def validate_path(cls, value: str) -> str:
        """Require a normalized, safe workspace-relative POSIX path."""
        normalized = value.strip()

        if (
            not normalized
            or "\x00" in normalized
            or "\\" in normalized
            or (
                len(normalized) >= 2
                and normalized[0].isalpha()
                and normalized[1] == ":"
            )
        ):
            raise ValueError("Snapshot file path must be a safe relative path.")

        path = PurePosixPath(normalized)

        if (
            path.is_absolute()
            or any(part in {"", ".", ".."} for part in normalized.split("/"))
            or not path.parts
        ):
            raise ValueError("Snapshot file path must be a safe relative path.")

        return normalized

    @field_validator("storage_ref")
    @classmethod
    def normalize_storage_ref(cls, value: str) -> str:
        """Trim and reject empty storage references."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("Storage reference must not be empty.")
        return normalized


class WorkspaceSnapshot(BaseModel):
    """Immutable reference to an exact workspace state and its file manifest."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[WorkspaceSnapshotId]
    workspace_id: ValidatedIdentifier[WorkspaceId]
    version: int = Field(gt=0)
    content_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    created_at: Timestamp
    created_by: ValidatedIdentifier[AgentId] | None = None
    files: tuple[WorkspaceSnapshotFile, ...] = ()

    @model_validator(mode="after")
    def validate_manifest(self) -> Self:
        """Require unique paths and deterministic manifest ordering."""
        paths = [file.path for file in self.files]

        if len(paths) != len(set(paths)):
            raise ValueError("Workspace snapshot manifest contains duplicate paths.")

        object.__setattr__(
            self,
            "files",
            tuple(sorted(self.files, key=lambda file: file.path)),
        )
        return self
