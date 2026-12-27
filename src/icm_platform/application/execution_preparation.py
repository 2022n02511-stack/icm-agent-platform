"""Resolve and validate all immutable references for an execution."""

from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol, TypeVar

from icm_platform.domain.agents import Agent, AgentRevision, AgentStatus
from icm_platform.domain.executions import ExecutionRequest
from icm_platform.domain.model_configs import ModelConfigSnapshot
from icm_platform.domain.primitives import (
    AgentId,
    AgentRevisionId,
    ModelConfigSnapshotId,
    RuntimeId,
    RuntimeRevisionId,
    TaskId,
    TaskRevisionId,
)
from icm_platform.domain.runtimes import Runtime, RuntimeRevision, RuntimeStatus
from icm_platform.domain.tasks import Task, TaskRevision, TaskStatus
from icm_platform.domain.workspaces import WorkspaceSnapshot

T = TypeVar("T")


class AgentRepository(Protocol):
    """Read access to agent identities and revisions."""

    def get(self, agent_id: AgentId) -> Agent | None: ...

    def get_revision(self, revision_id: AgentRevisionId) -> AgentRevision | None: ...


class TaskRepository(Protocol):
    """Read access to task identities and revisions."""

    def get(self, task_id: TaskId) -> Task | None: ...

    def get_revision(self, revision_id: TaskRevisionId) -> TaskRevision | None: ...


class RuntimeRepository(Protocol):
    """Read access to runtime identities and revisions."""

    def get(self, runtime_id: RuntimeId) -> Runtime | None: ...

    def get_revision(
        self, revision_id: RuntimeRevisionId
    ) -> RuntimeRevision | None: ...


class ModelConfigRepository(Protocol):
    """Read access to immutable model configuration snapshots."""

    def get_snapshot(
        self,
        snapshot_id: ModelConfigSnapshotId,
    ) -> ModelConfigSnapshot | None: ...


class WorkspaceRepository(Protocol):
    """Read access to immutable workspace snapshots."""

    def get_snapshot(self, snapshot_id: str) -> WorkspaceSnapshot | None: ...


class UnitOfWork(Protocol):
    """Transaction boundary for consistent reference resolution."""

    def __call__(self) -> AbstractContextManager[None]: ...


@dataclass(frozen=True, slots=True)
class ResolvedExecutionContext:
    """Validated immutable resources required to prepare an execution."""

    agent: Agent
    agent_revision: AgentRevision
    task: Task
    task_revision: TaskRevision
    runtime: Runtime
    runtime_revision: RuntimeRevision
    model_config: ModelConfigSnapshot
    workspace_snapshot: WorkspaceSnapshot


class ExecutionPreparationApplicationService:
    """Validate and resolve the exact resources pinned by an execution request."""

    def __init__(
        self,
        agent_repository: AgentRepository,
        task_repository: TaskRepository,
        runtime_repository: RuntimeRepository,
        model_config_repository: ModelConfigRepository,
        workspace_repository: WorkspaceRepository,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._agents = agent_repository
        self._tasks = task_repository
        self._runtimes = runtime_repository
        self._model_configs = model_config_repository
        self._workspaces = workspace_repository
        self._unit_of_work = unit_of_work

    def prepare(self, request: ExecutionRequest) -> ResolvedExecutionContext:
        """Resolve and validate all references without creating an execution."""
        with self._unit_of_work():
            agent_revision = self._require(
                self._agents.get_revision(request.agent_revision_id),
                "Agent revision",
                request.agent_revision_id,
            )
            agent = self._require(
                self._agents.get(agent_revision.agent_id),
                "Agent",
                agent_revision.agent_id,
            )

            if agent.status == AgentStatus.ARCHIVED:
                raise ValueError(f"Agent is archived: {agent.id}")

            task_revision = self._require(
                self._tasks.get_revision(request.task_revision_id),
                "Task revision",
                request.task_revision_id,
            )
            task = self._require(
                self._tasks.get(task_revision.task_id),
                "Task",
                task_revision.task_id,
            )

            if task.status == TaskStatus.ARCHIVED:
                raise ValueError(f"Task is archived: {task.id}")

            if agent_revision.runtime_id != request.runtime_id:
                raise ValueError(
                    "Requested runtime does not match the agent revision runtime."
                )

            if (
                agent_revision.model_config_snapshot_id
                != request.model_config_snapshot_id
            ):
                raise ValueError(
                    "Requested model configuration does not match the agent revision."
                )

            runtime = self._require(
                self._runtimes.get(request.runtime_id),
                "Runtime",
                request.runtime_id,
            )

            if runtime.status == RuntimeStatus.ARCHIVED:
                raise ValueError(f"Runtime is archived: {runtime.id}")

            runtime_revision = self._require(
                self._runtimes.get_revision(request.runtime_revision_id),
                "Runtime revision",
                request.runtime_revision_id,
            )

            if runtime_revision.runtime_id != runtime.id:
                raise ValueError(
                    f"Runtime revision {runtime_revision.id} does not belong to "
                    f"runtime {runtime.id}."
                )

            model_config = self._require(
                self._model_configs.get_snapshot(request.model_config_snapshot_id),
                "Model configuration snapshot",
                request.model_config_snapshot_id,
            )

            capture = request.workspace_capture
            if capture.failure_reason is not None:
                raise ValueError(f"Workspace capture failed: {capture.failure_reason}")

            if capture.snapshot_id is None:
                raise ValueError("Execution request has no workspace snapshot.")

            workspace_snapshot = self._require(
                self._workspaces.get_snapshot(str(capture.snapshot_id)),
                "Workspace snapshot",
                capture.snapshot_id,
            )

            return ResolvedExecutionContext(
                agent=agent,
                agent_revision=agent_revision,
                task=task,
                task_revision=task_revision,
                runtime=runtime,
                runtime_revision=runtime_revision,
                model_config=model_config,
                workspace_snapshot=workspace_snapshot,
            )

    @staticmethod
    def _require(value: T | None, resource: str, identifier: object) -> T:
        if value is None:
            raise ValueError(f"{resource} not found: {identifier}")
        return value
