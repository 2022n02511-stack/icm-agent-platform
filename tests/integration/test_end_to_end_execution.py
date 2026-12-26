"""End-to-end integration test for persisted LangGraph execution."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

from icm_platform.application.execution_lifecycle import (
    ExecutionLifecycleApplicationService,
)
from icm_platform.application.execution_orchestration import (
    ExecutionOrchestrationApplicationService,
)
from icm_platform.application.execution_preparation import (
    ExecutionPreparationApplicationService,
)
from icm_platform.application.execution_workspace_preparation import (
    ExecutionWorkspacePreparationApplicationService,
)
from icm_platform.application.runtime_execution import (
    RuntimeExecutionApplicationService,
)
from icm_platform.application.workspace_context import WorkspaceContextResolver
from icm_platform.application.workspace_materialization import (
    WorkspaceMaterializationApplicationService,
)
from icm_platform.application.workspace_snapshot_capture import (
    WorkspaceSnapshotCaptureApplicationService,
)
from icm_platform.domain.agents import Agent, AgentRevision
from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.executions import (
    AttemptStatus,
    ExecutionRequest,
    ExecutionStatus,
    WorkspaceCapture,
)
from icm_platform.domain.model_configs import ModelConfigSnapshot, ModelProvider
from icm_platform.domain.primitives import (
    AgentId,
    AgentRevisionId,
    EventId,
    ExecutionAttemptId,
    ExecutionId,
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
from icm_platform.domain.workspaces import Workspace
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories.agents import (
    SQLiteAgentRepository,
)
from icm_platform.infrastructure.persistence.repositories.attempts import (
    SQLiteExecutionAttemptRepository,
)
from icm_platform.infrastructure.persistence.repositories.events import (
    SQLiteExecutionEventRepository,
)
from icm_platform.infrastructure.persistence.repositories.executions import (
    SQLiteExecutionRepository,
)
from icm_platform.infrastructure.persistence.repositories.model_configs import (
    SQLiteModelConfigRepository,
)
from icm_platform.infrastructure.persistence.repositories.runtimes import (
    SQLiteRuntimeRepository,
)
from icm_platform.infrastructure.persistence.repositories.tasks import (
    SQLiteTaskRepository,
)
from icm_platform.infrastructure.persistence.repositories.workspaces import (
    SQLiteWorkspaceRepository,
)
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork
from icm_platform.infrastructure.runtimes.langgraph.adapter import (
    LangGraphRuntimeAdapter,
)
from icm_platform.infrastructure.runtimes.langgraph.graph_factory import (
    DefaultLangGraphFactory,
)
from icm_platform.infrastructure.storage.filesystem import FilesystemContentStorage
from icm_platform.infrastructure.workspaces.discovery import (
    WorkspaceDiscoveryService,
)
from icm_platform.infrastructure.workspaces.materialization import (
    FilesystemWorkspaceMaterializer,
)

CREATED_AT = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)


class FileReader:
    """Read workspace files as bytes."""

    def read_bytes(self, path: Path) -> bytes:
        return path.read_bytes()


class TextReader:
    """Read workspace files as UTF-8 text."""

    def read_text(self, path: Path) -> str:
        return path.read_text(encoding="utf-8")


class FakeModel:
    """Deterministic model implementation for integration testing."""

    def __init__(self) -> None:
        self.system_prompt = ""
        self.user_prompt = ""
        self.close_calls = 0

    async def generate(self, *, system_prompt: str, user_prompt: str) -> str:
        self.system_prompt = system_prompt
        self.user_prompt = user_prompt
        return "Research complete."

    async def aclose(self) -> None:
        self.close_calls += 1


class FakeModelResolver:
    """Return a deterministic model for any pinned model snapshot."""

    def __init__(self, model: FakeModel) -> None:
        self.model = model
        self.resolved_snapshot = None

    def resolve(self, snapshot: ModelConfigSnapshot) -> FakeModel:
        self.resolved_snapshot = snapshot
        return self.model


class WorkspaceDestinations:
    """Allocate an isolated workspace directory for an attempt."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def destination_for(
        self,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
    ) -> Path:
        parent = self.root / str(execution_id)
        parent.mkdir(parents=True, exist_ok=True)
        return parent / str(attempt_id)


def test_executes_and_persists_complete_langgraph_execution(
    tmp_path: Path,
) -> None:
    database = SQLiteDatabase(tmp_path / "execution.db")
    metadata.create_all(database.engine)

    unit_of_work = SQLiteUnitOfWork(database)
    connection_provider = database.connection_provider

    agent_repository = SQLiteAgentRepository(connection_provider)
    task_repository = SQLiteTaskRepository(connection_provider)
    runtime_repository = SQLiteRuntimeRepository(connection_provider)
    model_config_repository = SQLiteModelConfigRepository(connection_provider)
    workspace_repository = SQLiteWorkspaceRepository(connection_provider)

    execution_repository = SQLiteExecutionRepository(connection_provider)
    attempt_repository = SQLiteExecutionAttemptRepository(connection_provider)
    event_repository = SQLiteExecutionEventRepository(connection_provider)

    agent_id = AgentId("agent-1")
    agent_revision_id = AgentRevisionId("agent-revision-1")
    task_id = TaskId("task-1")
    task_revision_id = TaskRevisionId("task-revision-1")
    runtime_id = RuntimeId("runtime-1")
    runtime_revision_id = RuntimeRevisionId("runtime-revision-1")
    provider_id = ProviderId("provider-1")
    model_snapshot_id = ModelConfigSnapshotId("model-config-1")
    workspace_id = WorkspaceId("workspace-1")

    # Persist all immutable execution dependencies.
    with unit_of_work():
        agent_repository.save(
            Agent(
                id=agent_id,
                created_at=CREATED_AT,
                current_revision_id=agent_revision_id,
            )
        )
        agent_repository.save_revision(
            AgentRevision(
                id=agent_revision_id,
                agent_id=agent_id,
                revision_number=1,
                name="Research Agent",
                description="An agent for research.",
                runtime_id=runtime_id,
                model_config_snapshot_id=model_snapshot_id,
                configuration={},
                created_at=CREATED_AT,
            )
        )

        task_repository.save(
            Task(
                id=task_id,
                created_at=CREATED_AT,
                current_revision_id=task_revision_id,
            )
        )
        task_repository.save_revision(
            TaskRevision(
                id=task_revision_id,
                task_id=task_id,
                revision_number=1,
                name="Research Task",
                description="A research task.",
                instructions="Research the supplied topic and summarize findings.",
                created_at=CREATED_AT,
            )
        )

        runtime_repository.save(
            Runtime(
                id=runtime_id,
                created_at=CREATED_AT,
                current_revision_id=runtime_revision_id,
            )
        )
        runtime_repository.save_revision(
            RuntimeRevision(
                id=runtime_revision_id,
                runtime_id=runtime_id,
                revision_number=1,
                adapter_name="langgraph",
                adapter_version="1.0.0",
                configuration={},
                created_at=CREATED_AT,
            )
        )

        model_config_repository.save_provider(
            ModelProvider(
                id=provider_id,
                name="Test Provider",
                created_at=CREATED_AT,
            )
        )
        model_config_repository.save_snapshot(
            ModelConfigSnapshot(
                id=model_snapshot_id,
                provider_id=provider_id,
                model_name="test-model",
                parameters={"temperature": 0.0},
                credential_ref="secret://test/provider",
                base_url="https://example.invalid",
                created_at=CREATED_AT,
            )
        )

        workspace_repository.save_workspace(
            Workspace(
                id=workspace_id,
                created_at=CREATED_AT,
            )
        )

    # Create a real ICM workspace.
    source_workspace = tmp_path / "source-workspace"
    stage_directory = source_workspace / "stages" / "01-research"
    stage_directory.mkdir(parents=True)

    (source_workspace / "CLAUDE.md").write_text(
        "Root instructions: be concise.",
        encoding="utf-8",
    )
    (source_workspace / "CONTEXT.md").write_text(
        "Workspace context: research carefully.",
        encoding="utf-8",
    )
    (stage_directory / "CONTEXT.md").write_text(
        "\n".join(
            (
                "# Research stage",
                "Follow the research instructions.",
                "",
                "## Inputs",
                "| Source | File/Location | Section/Scope | Why |",
                "|---|---|---|---|",
            )
        ),
        encoding="utf-8",
    )

    content_storage = FilesystemContentStorage(tmp_path / "content")

    snapshot_capture = WorkspaceSnapshotCaptureApplicationService(
        repository=workspace_repository,
        discovery_reader=WorkspaceDiscoveryService(),
        file_reader=FileReader(),
        content_storage=content_storage,
        unit_of_work=unit_of_work,
        id_factory=lambda: WorkspaceSnapshotId("workspace-snapshot-1"),
        clock=lambda: CREATED_AT,
    )

    snapshot = snapshot_capture.capture(workspace_id, source_workspace)

    # Mutate the source after capture. Execution must still use the snapshot.
    (source_workspace / "CLAUDE.md").write_text(
        "MUTATED SOURCE: these instructions must not be used.",
        encoding="utf-8",
    )

    request = ExecutionRequest(
        agent_revision_id=agent_revision_id,
        task_revision_id=task_revision_id,
        runtime_id=runtime_id,
        runtime_revision_id=runtime_revision_id,
        model_config_snapshot_id=model_snapshot_id,
        workspace_capture=WorkspaceCapture(snapshot_id=snapshot.id),
        stage_path="stages/01-research",
        input={"topic": "agent architectures"},
    )

    execution_preparation = ExecutionPreparationApplicationService(
        agent_repository=agent_repository,
        task_repository=task_repository,
        runtime_repository=runtime_repository,
        model_config_repository=model_config_repository,
        workspace_repository=workspace_repository,
        unit_of_work=unit_of_work,
    )

    workspace_materialization = WorkspaceMaterializationApplicationService(
        content_reader=content_storage,
        file_materializer=FilesystemWorkspaceMaterializer(),
    )

    workspace_preparation = ExecutionWorkspacePreparationApplicationService(
        workspace_materializer=workspace_materialization,
        context_resolver=WorkspaceContextResolver(
            WorkspaceDiscoveryService(),
            TextReader(),
        ),
    )

    model = FakeModel()
    model_resolver = FakeModelResolver(model)

    graph_factory = DefaultLangGraphFactory(model_resolver)
    adapter = LangGraphRuntimeAdapter(
        runtime_id=runtime_id,
        graph_factory=graph_factory,
    )

    runtime_execution = RuntimeExecutionApplicationService(adapter)

    lifecycle = ExecutionLifecycleApplicationService(
        execution_repository=execution_repository,
        attempt_repository=attempt_repository,
        event_repository=event_repository,
        unit_of_work=unit_of_work,
    )

    event_ids = iter(
        (
            EventId("event-start"),
            EventId("event-output"),
            EventId("event-finish"),
        )
    )

    orchestration = ExecutionOrchestrationApplicationService(
        execution_preparation=execution_preparation,
        workspace_preparation=workspace_preparation,
        lifecycle=lifecycle,
        runtime_execution=runtime_execution,
        workspace_destinations=WorkspaceDestinations(tmp_path / "executions"),
        execution_id_factory=lambda: ExecutionId("execution-e2e"),
        attempt_id_factory=lambda: ExecutionAttemptId("attempt-e2e"),
        event_id_factory=lambda: next(event_ids),
        clock=lambda: CREATED_AT,
    )

    result = asyncio.run(orchestration.execute(request))

    # The execution and attempt completed successfully.
    assert result.execution.status is ExecutionStatus.SUCCEEDED
    assert result.attempt.status is AttemptStatus.SUCCEEDED
    assert result.cleanup_exception_type is None

    # The exact pinned model snapshot was resolved.
    with unit_of_work():
        persisted_model_snapshot = model_config_repository.get_snapshot(
            model_snapshot_id
        )

    assert model_resolver.resolved_snapshot == persisted_model_snapshot

    # The model received instructions and context from the captured snapshot.
    assert "Research the supplied topic" in model.system_prompt
    assert "Root instructions: be concise." in model.system_prompt
    assert "Workspace context: research carefully." in model.system_prompt
    assert "Follow the research instructions." in model.system_prompt
    assert "MUTATED SOURCE" not in model.system_prompt
    assert model.user_prompt == '{"topic": "agent architectures"}'

    # The graph's model resource was closed during runtime cleanup.
    assert model.close_calls == 1

    # Verify the actual persisted execution, attempt, and ordered events.
    with unit_of_work():
        persisted_execution = execution_repository.get(result.execution.id)
        persisted_attempts = attempt_repository.list_by_execution(result.execution.id)
        persisted_events = event_repository.list_by_execution(result.execution.id)

    assert persisted_execution is not None
    assert persisted_execution.status is ExecutionStatus.SUCCEEDED
    assert persisted_execution.current_attempt_id == result.attempt.id

    assert len(persisted_attempts) == 1
    assert persisted_attempts[0].status is AttemptStatus.SUCCEEDED

    assert [event.sequence for event in persisted_events] == [1, 2, 3]
    assert [event.event_type for event in persisted_events] == [
        ExecutionEventType.ATTEMPT_STARTED,
        ExecutionEventType.OUTPUT,
        ExecutionEventType.ATTEMPT_SUCCEEDED,
    ]

    database.close()
