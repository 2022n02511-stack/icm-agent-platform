"""Tests for execution preparation and reference resolution."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from icm_platform.application.execution_preparation import (
    ExecutionPreparationApplicationService,
)
from icm_platform.domain.agents import Agent, AgentRevision
from icm_platform.domain.executions import ExecutionRequest, WorkspaceCapture
from icm_platform.domain.model_configs import ModelConfigSnapshot
from icm_platform.domain.primitives import (
    AgentId,
    AgentRevisionId,
    ModelConfigSnapshotId,
    ProviderId,
    RuntimeId,
    RuntimeRevisionId,
    TaskId,
    TaskRevisionId,
    WorkspaceId,
    WorkspaceSnapshotId,
)
from icm_platform.domain.runtimes import Runtime, RuntimeRevision
from icm_platform.domain.tasks import Task, TaskRevision
from icm_platform.domain.workspaces import WorkspaceSnapshot

CREATED_AT = datetime(2026, 12, 26, tzinfo=UTC)


def make_request(**overrides: object) -> ExecutionRequest:
    values: dict[str, object] = {
        "agent_revision_id": AgentRevisionId("agent-revision-1"),
        "task_revision_id": TaskRevisionId("task-revision-1"),
        "runtime_id": RuntimeId("runtime-1"),
        "runtime_revision_id": RuntimeRevisionId("runtime-revision-1"),
        "model_config_snapshot_id": ModelConfigSnapshotId("model-config-1"),
        "workspace_capture": WorkspaceCapture(
            snapshot_id=WorkspaceSnapshotId("workspace-snapshot-1"),
        ),
        "input": {"topic": "agent architectures"},
    }
    values.update(overrides)
    return ExecutionRequest(**values)


def make_agent() -> Agent:
    return Agent(
        id=AgentId("agent-1"),
        created_at=CREATED_AT,
        current_revision_id=AgentRevisionId("agent-revision-1"),
    )


def make_agent_revision(**overrides: object) -> AgentRevision:
    values: dict[str, object] = {
        "id": AgentRevisionId("agent-revision-1"),
        "agent_id": AgentId("agent-1"),
        "revision_number": 1,
        "name": "Research Agent",
        "runtime_id": RuntimeId("runtime-1"),
        "model_config_snapshot_id": ModelConfigSnapshotId("model-config-1"),
        "configuration": {},
        "created_at": CREATED_AT,
    }
    values.update(overrides)
    return AgentRevision(**values)


def make_task() -> Task:
    return Task(
        id=TaskId("task-1"),
        created_at=CREATED_AT,
        current_revision_id=TaskRevisionId("task-revision-1"),
    )


def make_task_revision(**overrides: object) -> TaskRevision:
    values: dict[str, object] = {
        "id": TaskRevisionId("task-revision-1"),
        "task_id": TaskId("task-1"),
        "revision_number": 1,
        "name": "Research",
        "instructions": "Research the requested topic.",
        "created_at": CREATED_AT,
    }
    values.update(overrides)
    return TaskRevision(**values)


def make_runtime() -> Runtime:
    return Runtime(
        id=RuntimeId("runtime-1"),
        created_at=CREATED_AT,
        current_revision_id=RuntimeRevisionId("runtime-revision-1"),
    )


def make_runtime_revision(**overrides: object) -> RuntimeRevision:
    values: dict[str, object] = {
        "id": RuntimeRevisionId("runtime-revision-1"),
        "runtime_id": RuntimeId("runtime-1"),
        "revision_number": 1,
        "adapter_name": "langgraph",
        "adapter_version": "1.0.0",
        "created_at": CREATED_AT,
    }
    values.update(overrides)
    return RuntimeRevision(**values)


def make_model_config() -> ModelConfigSnapshot:
    return ModelConfigSnapshot(
        id=ModelConfigSnapshotId("model-config-1"),
        provider_id=ProviderId("provider-1"),
        model_name="test-model",
        created_at=CREATED_AT,
    )


def make_workspace_snapshot() -> WorkspaceSnapshot:
    return WorkspaceSnapshot(
        id=WorkspaceSnapshotId("workspace-snapshot-1"),
        workspace_id=WorkspaceId("workspace-1"),
        version=1,
        content_digest="a" * 64,
        created_at=CREATED_AT,
    )


class InMemoryRepository:
    def __init__(self) -> None:
        self.items: dict[object, Any] = {}
        self.revisions: dict[object, Any] = {}
        self.snapshots: dict[object, Any] = {}

    def get(self, identifier: object) -> Any:
        return self.items.get(identifier)

    def get_revision(self, identifier: object) -> Any:
        return self.revisions.get(identifier)

    def get_snapshot(self, identifier: object) -> Any:
        return self.snapshots.get(identifier)


class InMemoryUnitOfWork:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    @contextmanager
    def __call__(self) -> Iterator[None]:
        try:
            yield
        except Exception:
            self.rollbacks += 1
            raise
        else:
            self.commits += 1


@pytest.fixture
def application():
    agents = InMemoryRepository()
    tasks = InMemoryRepository()
    runtimes = InMemoryRepository()
    model_configs = InMemoryRepository()
    workspaces = InMemoryRepository()
    unit_of_work = InMemoryUnitOfWork()

    agent = make_agent()
    agent_revision = make_agent_revision()
    task = make_task()
    task_revision = make_task_revision()
    runtime = make_runtime()
    runtime_revision = make_runtime_revision()
    model_config = make_model_config()
    workspace_snapshot = make_workspace_snapshot()

    agents.items[agent.id] = agent
    agents.revisions[agent_revision.id] = agent_revision
    tasks.items[task.id] = task
    tasks.revisions[task_revision.id] = task_revision
    runtimes.items[runtime.id] = runtime
    runtimes.revisions[runtime_revision.id] = runtime_revision
    model_configs.snapshots[model_config.id] = model_config
    workspaces.snapshots[workspace_snapshot.id] = workspace_snapshot

    repositories = SimpleNamespace(
        agents=agents,
        tasks=tasks,
        runtimes=runtimes,
        model_configs=model_configs,
        workspaces=workspaces,
    )

    service = ExecutionPreparationApplicationService(
        agent_repository=agents,
        task_repository=tasks,
        runtime_repository=runtimes,
        model_config_repository=model_configs,
        workspace_repository=workspaces,
        unit_of_work=unit_of_work,
    )
    return service, repositories, unit_of_work


def test_accepts_historical_agent_revision(application) -> None:
    service, repositories, _ = application

    historical = make_agent_revision()
    current = make_agent_revision(
        id=AgentRevisionId("agent-revision-2"),
        revision_number=2,
        name="Research Agent v2",
    )

    repositories.agents.revisions[historical.id] = historical
    repositories.agents.revisions[current.id] = current
    repositories.agents.items[AgentId("agent-1")] = make_agent().model_copy(
        update={"current_revision_id": current.id},
    )

    result = service.prepare(make_request())

    assert result.agent_revision == historical


def test_accepts_historical_runtime_revision(application) -> None:
    service, repositories, _ = application

    historical = make_runtime_revision()
    current = make_runtime_revision(
        id=RuntimeRevisionId("runtime-revision-2"),
        revision_number=2,
        adapter_version="2.0.0",
    )

    repositories.runtimes.revisions[historical.id] = historical
    repositories.runtimes.revisions[current.id] = current
    repositories.runtimes.items[RuntimeId("runtime-1")] = make_runtime().model_copy(
        update={"current_revision_id": current.id},
    )

    result = service.prepare(make_request())

    assert result.runtime_revision == historical


def test_rejects_agent_revision_when_parent_is_missing(
    application,
) -> None:
    service, repositories, unit_of_work = application

    revision = make_agent_revision(
        agent_id=AgentId("another-agent"),
    )
    repositories.agents.revisions[revision.id] = revision

    with pytest.raises(ValueError, match="Agent not found"):
        service.prepare(make_request())

    assert unit_of_work.rollbacks == 1


def test_rejects_task_revision_when_parent_is_missing(
    application,
) -> None:
    service, repositories, unit_of_work = application

    revision = make_task_revision(
        task_id=TaskId("another-task"),
    )
    repositories.tasks.revisions[revision.id] = revision

    with pytest.raises(ValueError, match="Task not found"):
        service.prepare(make_request())

    assert unit_of_work.rollbacks == 1


def test_accepts_model_snapshot_without_provider_lookup(
    application,
) -> None:
    service, repositories, _ = application

    snapshot = make_model_config()
    repositories.model_configs.snapshots[snapshot.id] = snapshot

    result = service.prepare(make_request())

    assert result.model_config == snapshot


def test_accepts_historical_workspace_snapshot(application) -> None:
    service, repositories, _ = application

    snapshot = make_workspace_snapshot()
    repositories.workspaces.snapshots[snapshot.id] = snapshot

    result = service.prepare(make_request())

    assert result.workspace_snapshot == snapshot


def test_rejects_runtime_revision_belonging_to_another_runtime(
    application,
) -> None:
    service, repositories, unit_of_work = application

    revision = make_runtime_revision(
        runtime_id=RuntimeId("another-runtime"),
    )
    repositories.runtimes.revisions[revision.id] = revision

    with pytest.raises(ValueError, match="does not belong"):
        service.prepare(make_request())

    assert unit_of_work.rollbacks == 1


def test_preserves_credential_reference_without_loading_secret(
    application,
) -> None:
    service, repositories, _ = application

    snapshot = make_model_config().model_copy(
        update={"credential_ref": "secret://provider/api-key"},
    )
    repositories.model_configs.snapshots[snapshot.id] = snapshot

    result = service.prepare(make_request())

    assert result.model_config.credential_ref == snapshot.credential_ref
