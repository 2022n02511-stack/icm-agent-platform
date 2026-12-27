"""Task identity and immutable definition revision models."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from icm_platform.domain.primitives import (
    FrozenObject,
    TaskId,
    TaskRevisionId,
    Timestamp,
    ValidatedIdentifier,
    freeze_json,
)


class TaskStatus(StrEnum):
    """Lifecycle status of a task identity."""

    ACTIVE = "active"
    ARCHIVED = "archived"


class Task(BaseModel):
    """Stable identity of a task across definition revisions."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[TaskId]
    created_at: Timestamp
    current_revision_id: ValidatedIdentifier[TaskRevisionId] | None = None
    status: TaskStatus = TaskStatus.ACTIVE


class TaskRevision(BaseModel):
    """Immutable snapshot of a task definition."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[TaskRevisionId]
    task_id: ValidatedIdentifier[TaskId]
    revision_number: int = Field(gt=0)
    name: str = Field(min_length=1)
    description: str | None = None
    instructions: str = Field(min_length=1)
    input_schema: FrozenObject | None = None
    expected_output_schema: FrozenObject | None = None
    constraints: tuple[str, ...] = ()
    created_at: Timestamp

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        """Reject names that are empty after trimming whitespace."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("Task name must not be empty.")
        return normalized

    @field_validator("instructions")
    @classmethod
    def validate_instructions(cls, value: str) -> str:
        """Reject instructions that are empty after trimming whitespace."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("Task instructions must not be empty.")
        return normalized

    @field_validator(
        "input_schema",
        "expected_output_schema",
        mode="before",
    )
    @classmethod
    def freeze_schema(
        cls,
        value: object,
    ) -> FrozenObject | None:
        """Convert schema input into a deeply immutable JSON object."""
        if value is None:
            return None

        frozen = freeze_json(value)

        if not isinstance(frozen, FrozenObject):
            raise ValueError("Task schemas must be JSON objects.")

        return frozen

    @field_validator("constraints")
    @classmethod
    def normalize_constraints(
        cls,
        value: tuple[str, ...],
    ) -> tuple[str, ...]:
        """Normalize constraints and reject empty entries."""
        normalized = tuple(item.strip() for item in value)

        if any(not item for item in normalized):
            raise ValueError("Task constraints must not be empty.")

        return normalized
