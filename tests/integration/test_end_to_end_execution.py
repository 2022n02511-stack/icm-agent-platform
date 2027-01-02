"""End-to-end integration test for persisted LangGraph execution."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

from langchain_core.messages import AIMessage, BaseMessage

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
from icm_platform.application.tool_invocation import ToolInvoker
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
    FrozenObject,
    ModelConfigSnapshotId,
    PrincipalId,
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
from icm_platform.domain.tools import ToolInvocation
from icm_platform.domain.workspaces import Workspace
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories import (
    tool_approval_requests as approvals,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_reconciliations as reconciliations,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_reservations as reservations,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_snapshots as snapshots,
)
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
from icm_platform.infrastructure.persistence.tables.identities import principals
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
from icm_platform.infrastructure.workspaces.file_reader import (
    FilesystemWorkspaceFileReader,
)
from icm_platform.infrastructure.workspaces.materialization import (
    FilesystemWorkspaceMaterializer,
)

CREATED_AT = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
INITIATED_BY = PrincipalId("principal-1")


class NoOpToolInvoker:
    """Tool invoker for executions that do not exercise tool calls."""

    def invoke(self, invocation: ToolInvocation) -> FrozenObject:
        return FrozenObject(())


class NoOpToolInvokerFactory:
    """Provide a no-op invoker for the end-to-end execution test."""

    def create(
        self,
        *,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        agent_revision: AgentRevision,
    ) -> ToolInvoker:
        return NoOpToolInvoker()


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

    async def generate(self, *, messages: list[BaseMessage]) -> AIMessage:
        self.system_prompt = str(messages[0].content)
        self.user_prompt = str(messages[1].content)
        return AIMessage(content="Research complete.")

    async def aclose(self) -> None:
        self.close_calls += 1


class FailingFakeModel:
    """Model that fails during inference for integration testing."""

    def __init__(self) -> None:
        self.close_calls = 0

    async def generate(self, *, system_prompt: str, user_prompt: str) -> str:
        del system_prompt, user_prompt
        raise RuntimeError("Simulated model inference failure")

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


class ConcurrentModelBarrier:
    """Wait until all participating models have started inference."""

    def __init__(self, parties: int) -> None:
        self.parties = parties
        self.arrived = 0
        self.event = asyncio.Event()

    async def wait(self) -> None:
        self.arrived += 1
        if self.arrived == self.parties:
            self.event.set()
        await self.event.wait()


class ConcurrentFakeModel:
    """Record isolated prompts and wait for concurrent inference."""

    def __init__(self, barrier: ConcurrentModelBarrier) -> None:
        self.barrier = barrier
        self.system_prompt = ""
        self.user_prompt = ""
        self.close_calls = 0

    async def generate(self, *, messages: list[BaseMessage]) -> AIMessage:
        self.system_prompt = str(messages[0].content)
        self.user_prompt = str(messages[1].content)

        await self.barrier.wait()

        return AIMessage(content=f"completed:{self.user_prompt}")

    async def aclose(self) -> None:
        self.close_calls += 1


class ConcurrentFakeModelResolver:
    """Create a distinct model for every invocation."""

    def __init__(self, barrier: ConcurrentModelBarrier) -> None:
        self.barrier = barrier
        self.models: list[ConcurrentFakeModel] = []

    def resolve(self, snapshot: ModelConfigSnapshot) -> ConcurrentFakeModel:
        del snapshot
        model = ConcurrentFakeModel(self.barrier)
        self.models.append(model)
        return model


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


class RecordingWorkspaceDestinations(WorkspaceDestinations):
    """Record the workspace destination allocated to each attempt."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.destinations: dict[ExecutionId, Path] = {}

    def destination_for(
        self,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
    ) -> Path:
        destination = super().destination_for(execution_id, attempt_id)
        self.destinations[execution_id] = destination
        return destination


def test_executes_and_persists_complete_langgraph_execution(
    tmp_path: Path,
) -> None:
    database = SQLiteDatabase(tmp_path / "execution.db")
    metadata.create_all(database.engine)
    with database.engine.begin() as connection:
        connection.execute(
            principals.insert().values(
                id=INITIATED_BY,
                type="human",
                status="active",
                created_at=CREATED_AT.isoformat(),
            )
        )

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
                founding_owner_principal_id=INITIATED_BY,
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
        file_reader=FilesystemWorkspaceFileReader(),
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
        tool_invocation_reservation_repository=reservations.SQLiteToolInvocationReservationRepository(
            connection_provider
        ),
        tool_invocation_reconciliation_repository=(
            reconciliations.SQLiteToolInvocationReconciliationRepository(
                connection_provider
            )
        ),
        tool_invocation_snapshot_repository=(
            snapshots.SQLiteToolInvocationSnapshotRepository(connection_provider)
        ),
        tool_approval_request_repository=(
            approvals.SQLiteToolApprovalRequestRepository(connection_provider)
        ),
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
        tool_invoker_factory=NoOpToolInvokerFactory(),
        clock=lambda: CREATED_AT,
    )

    result = asyncio.run(orchestration.execute(request, INITIATED_BY))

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

    # Run two executions concurrently through the same application services.
    barrier = ConcurrentModelBarrier(parties=2)
    concurrent_resolver = ConcurrentFakeModelResolver(barrier)

    concurrent_adapter = LangGraphRuntimeAdapter(
        runtime_id=runtime_id,
        graph_factory=DefaultLangGraphFactory(concurrent_resolver),
    )

    concurrent_destinations = RecordingWorkspaceDestinations(
        tmp_path / "concurrent-executions"
    )

    concurrent_orchestration = ExecutionOrchestrationApplicationService(
        execution_preparation=execution_preparation,
        workspace_preparation=workspace_preparation,
        lifecycle=lifecycle,
        runtime_execution=RuntimeExecutionApplicationService(concurrent_adapter),
        workspace_destinations=concurrent_destinations,
        execution_id_factory=iter(
            (
                ExecutionId("execution-concurrent-1"),
                ExecutionId("execution-concurrent-2"),
            )
        ).__next__,
        attempt_id_factory=iter(
            (
                ExecutionAttemptId("attempt-concurrent-1"),
                ExecutionAttemptId("attempt-concurrent-2"),
            )
        ).__next__,
        event_id_factory=iter(
            EventId(f"concurrent-event-{index}") for index in range(1, 7)
        ).__next__,
        tool_invoker_factory=NoOpToolInvokerFactory(),
        clock=lambda: CREATED_AT,
    )

    first_request = request.model_copy(
        update={"input": {"topic": "first independent topic"}}
    )
    second_request = request.model_copy(
        update={"input": {"topic": "second independent topic"}}
    )

    async def execute_concurrently():
        return await asyncio.gather(
            concurrent_orchestration.execute(first_request, INITIATED_BY),
            concurrent_orchestration.execute(second_request, INITIATED_BY),
        )

    first_result, second_result = asyncio.run(execute_concurrently())

    # Each execution received a distinct, independently materialized workspace.
    destinations = concurrent_destinations.destinations

    first_workspace = destinations[first_result.execution.id]
    second_workspace = destinations[second_result.execution.id]

    assert first_workspace != second_workspace
    assert first_workspace.is_dir()
    assert second_workspace.is_dir()

    for workspace in (first_workspace, second_workspace):
        assert (workspace / "CLAUDE.md").read_text(
            encoding="utf-8"
        ) == "Root instructions: be concise."
        assert (workspace / "CONTEXT.md").read_text(
            encoding="utf-8"
        ) == "Workspace context: research carefully."
        assert (workspace / "stages" / "01-research" / "CONTEXT.md").is_file()

    # Both executions completed successfully and remained independent.
    assert first_result.execution.id != second_result.execution.id
    assert first_result.attempt.id != second_result.attempt.id

    for result in (first_result, second_result):
        assert result.execution.status is ExecutionStatus.SUCCEEDED
        assert result.attempt.status is AttemptStatus.SUCCEEDED
        assert result.cleanup_exception_type is None

    # Each execution received its own model instance and model lifecycle.
    assert len(concurrent_resolver.models) == 2
    assert concurrent_resolver.models[0] is not concurrent_resolver.models[1]
    assert all(model.close_calls == 1 for model in concurrent_resolver.models)

    prompts = {model.user_prompt for model in concurrent_resolver.models}
    assert prompts == {
        '{"topic": "first independent topic"}',
        '{"topic": "second independent topic"}',
    }

    # Both models received the expected immutable workspace context.
    for model in concurrent_resolver.models:
        assert "Root instructions: be concise." in model.system_prompt
        assert "MUTATED SOURCE" not in model.system_prompt

    # Verify that each execution has its own persisted attempt and event history.
    with unit_of_work():
        for result in (first_result, second_result):
            persisted_execution = execution_repository.get(result.execution.id)
            persisted_attempts = attempt_repository.list_by_execution(
                result.execution.id
            )
            persisted_events = event_repository.list_by_execution(result.execution.id)

            assert persisted_execution is not None
            assert persisted_execution.status is ExecutionStatus.SUCCEEDED
            assert len(persisted_attempts) == 1
            assert persisted_attempts[0].id == result.attempt.id
            assert persisted_attempts[0].status is AttemptStatus.SUCCEEDED

            assert [event.sequence for event in persisted_events] == [
                1,
                2,
                3,
            ]
            assert persisted_events[0].event_type is (
                ExecutionEventType.ATTEMPT_STARTED
            )
            assert persisted_events[-1].event_type is (
                ExecutionEventType.ATTEMPT_SUCCEEDED
            )

    # A model failure must propagate through the complete execution pipeline.
    failing_model = FailingFakeModel()
    failing_resolver = FakeModelResolver(failing_model)

    failing_adapter = LangGraphRuntimeAdapter(
        runtime_id=runtime_id,
        graph_factory=DefaultLangGraphFactory(failing_resolver),
    )

    failing_destinations = RecordingWorkspaceDestinations(
        tmp_path / "failing-executions"
    )

    failing_orchestration = ExecutionOrchestrationApplicationService(
        execution_preparation=execution_preparation,
        workspace_preparation=workspace_preparation,
        lifecycle=lifecycle,
        runtime_execution=RuntimeExecutionApplicationService(failing_adapter),
        workspace_destinations=failing_destinations,
        execution_id_factory=lambda: ExecutionId("execution-failing"),
        attempt_id_factory=lambda: ExecutionAttemptId("attempt-failing"),
        event_id_factory=iter(
            (
                EventId("event-failing-start"),
                EventId("event-failing-terminal"),
            )
        ).__next__,
        tool_invoker_factory=NoOpToolInvokerFactory(),
        clock=lambda: CREATED_AT,
    )

    failing_result = asyncio.run(failing_orchestration.execute(request, INITIATED_BY))

    assert failing_result.execution.status is ExecutionStatus.FAILED
    assert failing_result.attempt.status is AttemptStatus.FAILED
    assert failing_result.cleanup_exception_type is None

    # The model resource was closed despite inference failure.
    assert failing_model.close_calls == 1

    # The prepared workspace remains available for failure investigation.
    failing_workspace = failing_destinations.destinations[failing_result.execution.id]
    assert failing_workspace.is_dir()
    assert (failing_workspace / "CLAUDE.md").is_file()
    assert (failing_workspace / "CONTEXT.md").is_file()

    # Verify persisted execution, attempt, and terminal event.
    with unit_of_work():
        persisted_execution = execution_repository.get(failing_result.execution.id)
        persisted_attempts = attempt_repository.list_by_execution(
            failing_result.execution.id
        )
        persisted_events = event_repository.list_by_execution(
            failing_result.execution.id
        )

    assert persisted_execution is not None
    assert persisted_execution.status is ExecutionStatus.FAILED
    assert persisted_execution.current_attempt_id == failing_result.attempt.id

    assert len(persisted_attempts) == 1
    assert persisted_attempts[0].status is AttemptStatus.FAILED

    assert [event.sequence for event in persisted_events] == [1, 2]
    assert [event.event_type for event in persisted_events] == [
        ExecutionEventType.ATTEMPT_STARTED,
        ExecutionEventType.ATTEMPT_FAILED,
    ]

    database.close()
