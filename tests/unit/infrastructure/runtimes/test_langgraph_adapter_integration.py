"""Integration tests for the LangGraph runtime adapter and workflow factory."""

import asyncio
import os
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from icm_platform.application.execution_workspace_preparation import (
    PreparedExecutionWorkspace,
)
from icm_platform.application.runtime_adapter import RuntimeInvocation
from icm_platform.application.workspace_context import (
    WorkspaceContextPlan,
)
from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.executions import ExecutionPolicy
from icm_platform.domain.model_configs import ModelConfigSnapshot
from icm_platform.domain.primitives import (
    ExecutionId,
    FrozenObject,
    ProviderId,
    RuntimeId,
    freeze_json,
    utc_now,
)
from icm_platform.domain.runtimes import RuntimeEvent
from icm_platform.infrastructure.credentials import EnvironmentCredentialResolver
from icm_platform.infrastructure.runtimes.langgraph.adapter import (
    LangGraphRuntimeAdapter,
)
from icm_platform.infrastructure.runtimes.langgraph.gemini import (
    GeminiLangGraphModel,
    GeminiLangGraphModelFactory,
)
from icm_platform.infrastructure.runtimes.langgraph.graph_factory import (
    DefaultLangGraphFactory,
)
from icm_platform.infrastructure.runtimes.langgraph.provider_registry import (
    ProviderLangGraphModelResolver,
)


class FakeModel:
    """Record model prompts and return a predictable response."""

    def __init__(self) -> None:
        self.system_prompt: str | None = None
        self.user_prompt: str | None = None
        self.close_calls = 0

    async def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        self.system_prompt = system_prompt
        self.user_prompt = user_prompt
        return "Integration completed."

    async def aclose(self) -> None:
        self.close_calls += 1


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
                    permitted_root=workspace_root,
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
        tool_invoker=cast(object, SimpleNamespace()),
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

        assert model.close_calls == 1

        await adapter.cleanup(prepared)

        assert model.close_calls == 1

    asyncio.run(run_test())


@pytest.mark.skipif(
    not os.environ.get("GEMINI_API_KEY"),
    reason="Set GEMINI_API_KEY to run the live Gemini integration test.",
)
def test_adapter_executes_real_gemini_model(tmp_path: Path) -> None:
    """Exercise the real LangGraph-to-Gemini execution path."""

    class CapturingGeminiFactory:
        """Capture the created model so its client can be closed."""

        def __init__(self) -> None:
            self.delegate = GeminiLangGraphModelFactory(EnvironmentCredentialResolver())
            self.model: GeminiLangGraphModel | None = None

        def create(self, snapshot: ModelConfigSnapshot) -> GeminiLangGraphModel:
            self.model = self.delegate.create(snapshot)
            return self.model

    async def run_test() -> None:
        provider_id = cast(ProviderId, "live-gemini")
        runtime_id = cast(RuntimeId, "runtime-test")

        snapshot = ModelConfigSnapshot(
            id="live-gemini-snapshot",
            provider_id=provider_id,
            model_name=os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
            parameters={"temperature": 0.1, "max_tokens": 256},
            credential_ref="env://GEMINI_API_KEY",
            base_url=None,
            created_at=utc_now(),
        )

        invocation = make_invocation(tmp_path)
        resolved_context = SimpleNamespace(
            runtime=invocation.resolved_context.runtime,
            task_revision=invocation.resolved_context.task_revision,
            model_config=snapshot,
        )
        invocation = replace(
            invocation,
            resolved_context=cast(
                object,
                resolved_context,
            ),
        )

        gemini_factory = CapturingGeminiFactory()
        resolver = ProviderLangGraphModelResolver({provider_id: gemini_factory})
        adapter = LangGraphRuntimeAdapter(
            runtime_id=runtime_id,
            graph_factory=DefaultLangGraphFactory(resolver),
        )

        prepared = None

        try:
            validation = await adapter.validate(invocation)
            assert validation.valid

            prepared = await adapter.prepare(invocation)
            events = await collect_events(adapter.execute(prepared))

            output_events = [
                event
                for event in events
                if event.event_type == ExecutionEventType.OUTPUT
            ]
            terminal_events = [
                event
                for event in events
                if event.event_type
                in {
                    ExecutionEventType.ATTEMPT_SUCCEEDED,
                    ExecutionEventType.ATTEMPT_FAILED,
                }
            ]

            assert output_events
            assert len(terminal_events) == 1

            terminal = terminal_events[0]
            assert terminal.event_type == ExecutionEventType.ATTEMPT_SUCCEEDED

            response = output_events[-1].payload["data"]["agent"]["response"]
            assert isinstance(response, str)
            assert response.strip()

            assert gemini_factory.model is not None

        finally:
            if prepared is not None:
                await adapter.cleanup(prepared)

    asyncio.run(run_test())


def test_cleanup_closes_model_after_execution_failure(
    tmp_path: Path,
) -> None:
    async def run_test() -> None:
        class FailingModel(FakeModel):
            async def generate(
                self,
                *,
                system_prompt: str,
                user_prompt: str,
            ) -> str:
                raise RuntimeError("Simulated model failure.")

        model = FailingModel()
        resolver = FakeModelResolver(model)
        adapter = LangGraphRuntimeAdapter(
            runtime_id=cast(RuntimeId, "runtime-test"),
            graph_factory=DefaultLangGraphFactory(resolver),
        )

        invocation = make_invocation(tmp_path)
        prepared = await adapter.prepare(invocation)

        events = await collect_events(adapter.execute(prepared))

        assert events[-1].event_type == ExecutionEventType.ATTEMPT_FAILED
        assert model.close_calls == 0

        await adapter.cleanup(prepared)

        assert model.close_calls == 1

    asyncio.run(run_test())
