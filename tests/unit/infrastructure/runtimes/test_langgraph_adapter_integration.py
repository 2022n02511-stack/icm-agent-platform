"""Integration tests for the LangGraph runtime adapter and workflow factory."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast

from icm_platform.application.execution_workspace_preparation import (
    PreparedExecutionWorkspace,
)
from icm_platform.application.runtime_adapter import RuntimeInvocation
from icm_platform.application.workspace_context import (
    WorkspaceContextPlan,
)
from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.executions import ExecutionPolicy
from icm_platform.domain.primitives import (
    ExecutionId,
    FrozenObject,
    RuntimeId,
    freeze_json,
)
from icm_platform.domain.runtimes import RuntimeEvent
from icm_platform.infrastructure.runtimes.langgraph.adapter import (
    LangGraphRuntimeAdapter,
)
from icm_platform.infrastructure.runtimes.langgraph.graph_factory import (
    DefaultLangGraphFactory,
)


class FakeModel:
    """Return a deterministic response while recording prompts."""

    def __init__(self) -> None:
        self.system_prompt: str | None = None
        self.user_prompt: str | None = None

    async def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        self.system_prompt = system_prompt
        self.user_prompt = user_prompt
        return "Integration completed."


class FakeModelResolver:
    """Return a model and record the requested snapshot."""

    def __init__(self, model: FakeModel) -> None:
        self.model = model
        self.received_snapshot = None

    def resolve(self, snapshot) -> FakeModel:
        self.received_snapshot = snapshot
        return self.model


def make_invocation(tmp_path: Path) -> RuntimeInvocation:
    """Build an invocation with a materialized workspace and task instructions."""
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()

    context_file = workspace_root / "AGENTS.md"
    context_file.write_text(
        "Use the supplied workspace context.",
        encoding="utf-8",
    )

    workspace = PreparedExecutionWorkspace(
        workspace_root=workspace_root,
        context_plan=WorkspaceContextPlan(
            resources=(
                SimpleNamespace(
                    layer=0,
                    path=context_file,
                    scope="global",
                    reason="Root instructions",
                    source="test",
                ),
            ),
            diagnostics=(),
        ),
    )

    resolved_context = SimpleNamespace(
        runtime=SimpleNamespace(
            id=cast(RuntimeId, "runtime-test"),
        ),
        task_revision=SimpleNamespace(
            instructions="Complete the integration task.",
        ),
        model_config=SimpleNamespace(
            id="model-config-test",
            provider_id="provider-test",
            model_name="test-model",
            parameters=freeze_json({}),
            credential_ref=None,
            base_url=None,
        ),
    )

    return RuntimeInvocation(
        execution_id=cast(ExecutionId, "execution-test"),
        resolved_context=cast(object, resolved_context),  # type: ignore[arg-type]
        workspace=workspace,
        input=cast(
            FrozenObject,
            freeze_json({"task": "integration"}),
        ),
        policy=cast(ExecutionPolicy, SimpleNamespace()),
    )


async def collect_events(
    events: AsyncIterator[RuntimeEvent],
) -> list[RuntimeEvent]:
    return [event async for event in events]


def test_adapter_executes_real_langgraph_workflow(tmp_path: Path) -> None:
    async def run_test() -> None:
        runtime_id = cast(RuntimeId, "runtime-test")

        model = FakeModel()
        resolver = FakeModelResolver(model)
        factory = DefaultLangGraphFactory(resolver)

        adapter = LangGraphRuntimeAdapter(
            runtime_id=runtime_id,
            graph_factory=factory,
        )

        invocation = make_invocation(tmp_path)

        validation = await adapter.validate(invocation)
        assert validation.valid is True

        prepared = await adapter.prepare(invocation)
        events = await collect_events(adapter.execute(prepared))

        assert resolver.received_snapshot is invocation.resolved_context.model_config
        assert model.system_prompt is not None
        assert "Complete the integration task." in model.system_prompt
        assert "Use the supplied workspace context." in model.system_prompt
        assert model.user_prompt == '{"task": "integration"}'

        assert len(events) == 2

        output_event, terminal_event = events

        assert output_event.event_type == ExecutionEventType.OUTPUT
        assert (
            output_event.payload["data"]["agent"]["response"]
            == "Integration completed."
        )

        assert terminal_event.event_type == ExecutionEventType.ATTEMPT_SUCCEEDED

        await adapter.cleanup(prepared)

    asyncio.run(run_test())
