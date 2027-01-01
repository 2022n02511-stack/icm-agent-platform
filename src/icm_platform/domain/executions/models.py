"""Execution identity, request, and attempt models."""

from collections.abc import Mapping
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from icm_platform.domain.executions.policy import ExecutionPolicy
from icm_platform.domain.primitives import (
    AgentRevisionId,
    ExecutionAttemptId,
    ExecutionId,
    FrozenObject,
    ModelConfigSnapshotId,
    PrincipalId,
    RuntimeId,
    RuntimeRevisionId,
    TaskRevisionId,
    Timestamp,
    ValidatedIdentifier,
    WorkspaceSnapshotId,
    freeze_json,
)


class ExecutionStatus(StrEnum):
    """Lifecycle status of an overall execution."""

    PENDING = "pending"
    RUNNING = "running"
    SUSPENDED = "suspended"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class AttemptStatus(StrEnum):
    """Lifecycle status of an individual execution attempt."""

    PENDING = "pending"
    RUNNING = "running"
    SUSPENDED = "suspended"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class WorkspaceCapture(BaseModel):
    """Outcome of capturing the workspace state for an execution."""

    model_config = ConfigDict(frozen=True)

    snapshot_id: ValidatedIdentifier[WorkspaceSnapshotId] | None = None
    failure_reason: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_capture(self) -> Self:
        """Require either a snapshot or a capture failure, but not both."""
        if (self.snapshot_id is None) == (self.failure_reason is None):
            raise ValueError(
                "Exactly one of snapshot_id or failure_reason must be set."
            )

        if self.failure_reason is not None:
            normalized = self.failure_reason.strip()
            if not normalized:
                raise ValueError("Failure reason must not be empty.")
            object.__setattr__(self, "failure_reason", normalized)

        return self


def _freeze_execution_input(value: object) -> FrozenObject:
    """Convert input into a deeply immutable JSON object."""
    try:
        frozen = freeze_json(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid execution input: {exc}") from exc

    if not isinstance(frozen, FrozenObject):
        raise ValueError("Execution input must be a JSON object.")

    return frozen


class ExecutionRequest(BaseModel):
    """Immutable snapshot of the original execution request."""

    model_config = ConfigDict(frozen=True)

    agent_revision_id: ValidatedIdentifier[AgentRevisionId]
    task_revision_id: ValidatedIdentifier[TaskRevisionId]
    runtime_id: ValidatedIdentifier[RuntimeId]
    runtime_revision_id: ValidatedIdentifier[RuntimeRevisionId]
    model_config_snapshot_id: ValidatedIdentifier[ModelConfigSnapshotId]
    workspace_capture: WorkspaceCapture
    policy: ExecutionPolicy = Field(default_factory=ExecutionPolicy)
    input: FrozenObject
    stage_path: str | None = None

    @model_validator(mode="before")
    @classmethod
    def freeze_input(cls, value: object) -> object:
        """Freeze the request input before model validation."""
        if not isinstance(value, Mapping) or "input" not in value:
            return value

        data = dict(value)
        data["input"] = _freeze_execution_input(data["input"])
        return data

    @field_validator("stage_path")
    @classmethod
    def validate_stage_path(cls, value: str | None) -> str | None:
        if value is None:
            return None

        if not value or value != value.strip() or "\\" in value:
            raise ValueError("Stage path must be a canonical workspace-relative path.")

        path = PurePosixPath(value)

        if (
            path.is_absolute()
            or len(path.parts) != 2
            or path.parts[0] != "stages"
            or path.parts[1] in {"", ".", ".."}
            or path.as_posix() != value
        ):
            raise ValueError(
                "Stage path must identify a direct child of the stages directory."
            )

        return value


class Execution(BaseModel):
    """One immutable execution request with its own attempt history.

    Recovery creates a new execution linked to the interrupted execution.
    """

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[ExecutionId]
    initiated_by_principal_id: ValidatedIdentifier[PrincipalId]
    request: ExecutionRequest
    created_at: Timestamp
    status: ExecutionStatus = ExecutionStatus.PENDING
    current_attempt_id: ValidatedIdentifier[ExecutionAttemptId] | None = None
    recovered_from_execution_id: ValidatedIdentifier[ExecutionId] | None = None


class ExecutionAttempt(BaseModel):
    """One individual run of an execution."""

    model_config = ConfigDict(frozen=True)

    id: ValidatedIdentifier[ExecutionAttemptId]
    execution_id: ValidatedIdentifier[ExecutionId]
    attempt_number: int = Field(gt=0)
    status: AttemptStatus = AttemptStatus.PENDING
    created_at: Timestamp
    started_at: Timestamp | None = None
    finished_at: Timestamp | None = None
    recovered_from_attempt_id: ValidatedIdentifier[ExecutionAttemptId] | None = None

    @model_validator(mode="after")
    def validate_timestamps(self) -> Self:
        """Ensure attempt timestamps match its lifecycle status."""
        if self.status == AttemptStatus.PENDING:
            if self.started_at is not None or self.finished_at is not None:
                raise ValueError("Pending attempt cannot have lifecycle timestamps.")

        elif self.status in (AttemptStatus.RUNNING, AttemptStatus.SUSPENDED):
            if self.started_at is None:
                raise ValueError(
                    "Running or suspended attempt must have a start timestamp."
                )
            if self.finished_at is not None:
                raise ValueError(
                    "Running or suspended attempt cannot have a finish timestamp."
                )

        else:
            if self.started_at is None or self.finished_at is None:
                raise ValueError(
                    "Terminal attempt must have start and finish timestamps."
                )

        if self.started_at is not None and self.started_at < self.created_at:
            raise ValueError("Attempt cannot start before it was created.")

        if self.finished_at is not None and self.finished_at < self.created_at:
            raise ValueError("Attempt cannot finish before it was created.")

        if (
            self.started_at is not None
            and self.finished_at is not None
            and self.finished_at < self.started_at
        ):
            raise ValueError("Attempt cannot finish before it was started.")

        return self
