"""Agent identity and immutable configuration revision models."""

from enum import StrEnum
from typing import Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from icm_platform.domain.primitives import (
    AgentId,
    AgentRevisionId,
    FrozenObject,
    ModelConfigSnapshotId,
    RuntimeId,
    Timestamp,
    ValidatedIdentifier,
    freeze_json,
)
from icm_platform.domain.tools import ToolGrant


class AgentStatus(StrEnum):
    """Lifecycle status of an agent identity."""

    ACTIVE = "active"
    ARCHIVED = "archived"


class Agent(BaseModel):
    """Stable identity of an agent across configuration revisions."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[AgentId]
    created_at: Timestamp
    current_revision_id: ValidatedIdentifier[AgentRevisionId] | None = None
    status: AgentStatus = AgentStatus.ACTIVE


class AgentRevision(BaseModel):
    """Immutable snapshot of an agent's configuration."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[AgentRevisionId]
    agent_id: ValidatedIdentifier[AgentId]
    revision_number: int = Field(gt=0)
    name: str = Field(min_length=1)
    description: str | None = None
    runtime_id: ValidatedIdentifier[RuntimeId]
    model_config_snapshot_id: ValidatedIdentifier[ModelConfigSnapshotId]
    configuration: FrozenObject
    tool_grants: tuple[ToolGrant, ...] = ()
    created_at: Timestamp

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        """Reject names that are empty after trimming whitespace."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("Agent name must not be empty.")
        return normalized

    @field_validator("configuration", mode="before")
    @classmethod
    def freeze_configuration(cls, value: object) -> FrozenObject:
        """Convert configuration input into a deeply immutable JSON object."""
        frozen = freeze_json(value)

        if not isinstance(frozen, FrozenObject):
            raise ValueError("Agent configuration must be a JSON object.")

        return frozen

    @model_validator(mode="after")
    def validate_revision(self) -> Self:
        """Reserve a validation point for future revision invariants."""
        tool_ids = [grant.tool_id for grant in self.tool_grants]
        if len(tool_ids) != len(set(tool_ids)):
            raise ValueError("Agent revision tool grants must have unique tool IDs.")
        return self
