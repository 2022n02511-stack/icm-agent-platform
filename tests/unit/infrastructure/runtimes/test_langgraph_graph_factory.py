"""Tests for the default LangGraph workflow factory."""

import asyncio
from contextlib import aclosing
from pathlib import Path
from types import SimpleNamespace
from typing import cast

from langchain_core.messages import AIMessage, BaseMessage

from icm_platform.application.execution_workspace_preparation import (
    PreparedExecutionWorkspace,
)
from icm_platform.application.runtime_adapter import RuntimeInvocation
from icm_platform.application.workspace_context import (
    WorkspaceContextPlan,
)
from icm_platform.domain.primitives import freeze_json
from icm_platform.infrastructure.runtimes.langgraph.graph_factory import (
    DefaultLangGraphFactory,
)


class FakeModel:
    """Record model prompts and return a predictable response."""

    def __init__(self) -> None:
        self.system_prompt: str | None = None
        self.user_prompt: str | None = None
        self.close_calls = 0

    async def generate(self, *, messages: list[BaseMessage]) -> str:
        self.system_prompt = str(messages[0].content)
        self.user_prompt = str(messages[1].content)
        return AIMessage(content="Task completed.")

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
    """Create a minimal invocation for factory tests."""
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()

    context_file = workspace_root / "AGENTS.md"
    context_file.write_text(
        "Follow the workspace instructions.",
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
        task_revision=SimpleNamespace(
            instructions="Complete the requested task.",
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

    return cast(
        RuntimeInvocation,
        SimpleNamespace(
            resolved_context=resolved_context,
            workspace=workspace,
            input=freeze_json({"task": "test", "count": 2}),
        ),
    )


def test_factory_builds_and_executes_workflow(tmp_path: Path) -> None:
    async def run_test() -> None:
        model = FakeModel()
        resolver = FakeModelResolver(model)
        factory = DefaultLangGraphFactory(resolver)
        invocation = make_invocation(tmp_path)

        runnable = factory.build(invocation)

        chunks = [
            chunk
            async for chunk in runnable.astream(
                {},
                stream_mode="updates",
                version="v2",
            )
        ]

        assert resolver.received_snapshot is invocation.resolved_context.model_config
        assert model.system_prompt is not None
        assert "Complete the requested task." in model.system_prompt
        assert "Follow the workspace instructions." in model.system_prompt
        assert model.user_prompt == '{"count": 2, "task": "test"}'

        assert len(chunks) == 1
        assert chunks[0]["type"] == "updates"
        assert chunks[0]["data"]["agent"]["response"] == "Task completed."

    asyncio.run(run_test())


def test_factory_uses_the_supplied_input(tmp_path: Path) -> None:
    async def run_test() -> None:
        model = FakeModel()
        resolver = FakeModelResolver(model)
        factory = DefaultLangGraphFactory(resolver)
        invocation = make_invocation(tmp_path)

        runnable = factory.build(invocation)

        async with aclosing(
            runnable.astream(
                {},
                stream_mode="updates",
                version="v2",
            )
        ) as stream:
            await anext(stream)

        assert resolver.received_snapshot is invocation.resolved_context.model_config
        assert model.user_prompt == '{"count": 2, "task": "test"}'

    asyncio.run(run_test())


def test_aclose_can_retry_after_model_close_failure(
    tmp_path: Path,
) -> None:
    async def run_test() -> None:
        class FailingCloseModel(FakeModel):
            def __init__(self) -> None:
                super().__init__()
                self.fail_first_close = True

            async def aclose(self) -> None:
                self.close_calls += 1
                if self.fail_first_close:
                    self.fail_first_close = False
                    raise RuntimeError("Simulated close failure.")

        model = FailingCloseModel()
        resolver = FakeModelResolver(model)
        factory = DefaultLangGraphFactory(resolver)
        runnable = factory.build(make_invocation(tmp_path))

        try:
            await runnable.aclose()
        except RuntimeError as exc:
            assert str(exc) == "Simulated close failure."
        else:
            raise AssertionError("Expected the first close attempt to fail.")

        assert model.close_calls == 1

        await runnable.aclose()
        assert model.close_calls == 2

        await runnable.aclose()
        assert model.close_calls == 2

    asyncio.run(run_test())


def test_concurrent_aclose_closes_model_once(
    tmp_path: Path,
) -> None:
    async def run_test() -> None:
        class BlockingCloseModel(FakeModel):
            def __init__(self) -> None:
                super().__init__()
                self.close_started = asyncio.Event()
                self.allow_close = asyncio.Event()

            async def aclose(self) -> None:
                self.close_calls += 1
                self.close_started.set()
                await self.allow_close.wait()

        model = BlockingCloseModel()
        resolver = FakeModelResolver(model)
        factory = DefaultLangGraphFactory(resolver)
        runnable = factory.build(make_invocation(tmp_path))

        first = asyncio.create_task(runnable.aclose())
        await model.close_started.wait()

        second = asyncio.create_task(runnable.aclose())
        await asyncio.sleep(0)

        model.allow_close.set()
        await asyncio.gather(first, second)

        assert model.close_calls == 1

        await runnable.aclose()
        assert model.close_calls == 1

    asyncio.run(run_test())


def test_aclose_can_retry_after_close_is_cancelled(
    tmp_path: Path,
) -> None:
    async def run_test() -> None:
        class BlockingCloseModel(FakeModel):
            def __init__(self) -> None:
                super().__init__()
                self.close_started = asyncio.Event()
                self.close_cancelled = asyncio.Event()

            async def aclose(self) -> None:
                self.close_calls += 1
                self.close_started.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    self.close_cancelled.set()
                    raise

        model = BlockingCloseModel()
        factory = DefaultLangGraphFactory(FakeModelResolver(model))
        runnable = factory.build(make_invocation(tmp_path))

        close_task = asyncio.create_task(runnable.aclose())
        await model.close_started.wait()

        close_task.cancel()

        try:
            await close_task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("Expected close cancellation.")

        assert model.close_cancelled.is_set()
        assert model.close_calls == 1

        # A subsequent caller must be able to acquire the lock and retry.
        model.close_started.clear()
        retry_task = asyncio.create_task(runnable.aclose())
        await model.close_started.wait()

        retry_task.cancel()
        try:
            await retry_task
        except asyncio.CancelledError:
            pass

        assert model.close_calls == 2

    asyncio.run(run_test())


def test_cancelling_waiting_aclose_does_not_cancel_active_close(
    tmp_path: Path,
) -> None:
    async def run_test() -> None:
        class BlockingCloseModel(FakeModel):
            def __init__(self) -> None:
                super().__init__()
                self.close_started = asyncio.Event()
                self.allow_close = asyncio.Event()

            async def aclose(self) -> None:
                self.close_calls += 1
                self.close_started.set()
                await self.allow_close.wait()

        model = BlockingCloseModel()
        factory = DefaultLangGraphFactory(FakeModelResolver(model))
        runnable = factory.build(make_invocation(tmp_path))

        active_close = asyncio.create_task(runnable.aclose())
        await model.close_started.wait()

        waiting_close = asyncio.create_task(runnable.aclose())
        await asyncio.sleep(0)

        waiting_close.cancel()
        try:
            await waiting_close
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("Expected waiting close to be cancelled.")

        assert model.close_calls == 1
        assert not active_close.done()

        model.allow_close.set()
        await active_close

        assert model.close_calls == 1

        await runnable.aclose()
        assert model.close_calls == 1

    asyncio.run(run_test())
