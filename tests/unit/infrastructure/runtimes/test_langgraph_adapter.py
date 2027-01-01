import asyncio
from collections.abc import AsyncIterator, Mapping
from types import SimpleNamespace
from typing import cast

import pytest

from icm_platform.application.execution_preparation import (
    ResolvedExecutionContext,
)
from icm_platform.application.execution_workspace_preparation import (
    PreparedExecutionWorkspace,
)
from icm_platform.application.runtime_adapter import RuntimeInvocation
from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.executions import ExecutionPolicy
from icm_platform.domain.primitives import (
    ExecutionId,
    FrozenObject,
    RuntimeId,
    freeze_json,
)
from icm_platform.domain.runtimes import PreparedExecution, RuntimeEvent
from icm_platform.infrastructure.runtimes.langgraph.adapter import (
    LangGraphRuntimeAdapter,
)


class FakeGraph:
    def __init__(
        self,
        chunks: tuple[Mapping[str, object], ...] = (),
        error: Exception | None = None,
    ) -> None:
        self.chunks = chunks
        self.error = error
        self.received_input: Mapping[str, object] | None = None
        self.close_calls = 0

    async def aclose(self) -> None:
        self.close_calls += 1

    async def astream(
        self,
        input: Mapping[str, object],
        *,
        stream_mode: str,
        version: str,
    ) -> AsyncIterator[Mapping[str, object]]:
        self.received_input = input
        assert stream_mode == "updates"
        assert version == "v2"

        for chunk in self.chunks:
            yield chunk

        if self.error is not None:
            raise self.error


class FakeGraphFactory:
    def __init__(self, graph: FakeGraph) -> None:
        self.graph = graph
        self.received_invocation: RuntimeInvocation | None = None

    def build(self, invocation: RuntimeInvocation) -> FakeGraph:
        self.received_invocation = invocation
        return self.graph


@pytest.fixture
def runtime_id() -> RuntimeId:
    return cast(RuntimeId, "runtime-test")


def make_invocation(
    runtime_id: RuntimeId,
    *,
    input_data: dict[str, object] | None = None,
) -> RuntimeInvocation:
    resolved_context = SimpleNamespace(
        runtime=SimpleNamespace(id=runtime_id),
    )
    workspace = SimpleNamespace()

    return RuntimeInvocation(
        execution_id=cast(ExecutionId, "execution-test"),
        resolved_context=cast(ResolvedExecutionContext, resolved_context),
        workspace=cast(PreparedExecutionWorkspace, workspace),
        input=cast(
            FrozenObject,
            freeze_json(input_data or {"message": "hello"}),
        ),
        policy=cast(ExecutionPolicy, SimpleNamespace()),
        tool_invoker=cast(object, SimpleNamespace()),
    )


async def collect_events(
    adapter: LangGraphRuntimeAdapter,
    prepared: PreparedExecution,
) -> list[RuntimeEvent]:
    return [event async for event in adapter.execute(prepared)]


def test_capabilities_report_currently_supported_features(
    runtime_id: RuntimeId,
) -> None:
    adapter = LangGraphRuntimeAdapter(runtime_id, FakeGraphFactory(FakeGraph()))

    capabilities = asyncio.run(adapter.capabilities())

    assert capabilities.runtime_id == runtime_id
    assert capabilities.streaming is True
    assert capabilities.cancellation is False
    assert capabilities.checkpointing is False
    assert capabilities.recovery is False
    assert capabilities.human_approval is False
    assert "streaming" in capabilities.supported_features


def test_validate_rejects_different_runtime(
    runtime_id: RuntimeId,
) -> None:
    adapter = LangGraphRuntimeAdapter(runtime_id, FakeGraphFactory(FakeGraph()))
    invocation = make_invocation(cast(RuntimeId, "another-runtime"))

    result = asyncio.run(adapter.validate(invocation))

    assert result.valid is False
    assert result.failure is not None
    assert result.failure.code == "runtime_mismatch"


def test_prepare_builds_graph_for_valid_invocation(
    runtime_id: RuntimeId,
) -> None:
    graph = FakeGraph()
    factory = FakeGraphFactory(graph)
    adapter = LangGraphRuntimeAdapter(runtime_id, factory)
    invocation = make_invocation(runtime_id)

    prepared = asyncio.run(adapter.prepare(invocation))

    assert prepared.runtime_id == runtime_id
    assert factory.received_invocation is invocation


def test_prepare_rejects_different_runtime(
    runtime_id: RuntimeId,
) -> None:
    adapter = LangGraphRuntimeAdapter(runtime_id, FakeGraphFactory(FakeGraph()))
    invocation = make_invocation(cast(RuntimeId, "another-runtime"))

    with pytest.raises(ValueError, match="different runtime"):
        asyncio.run(adapter.prepare(invocation))


def test_execute_normalizes_stream_and_emits_success(
    runtime_id: RuntimeId,
) -> None:
    graph = FakeGraph(
        chunks=(
            {
                "type": "updates",
                "ns": (),
                "data": {"node": {"result": "hello"}},
            },
        )
    )
    adapter = LangGraphRuntimeAdapter(runtime_id, FakeGraphFactory(graph))
    invocation = make_invocation(runtime_id)
    prepared = asyncio.run(adapter.prepare(invocation))

    events = asyncio.run(collect_events(adapter, prepared))

    assert len(events) == 2
    assert events[0].event_type == ExecutionEventType.OUTPUT
    assert events[0].payload["data"] == {"node": {"result": "hello"}}
    assert events[1].event_type == ExecutionEventType.ATTEMPT_SUCCEEDED
    assert graph.received_input == {"message": "hello"}


def test_execute_emits_failure_when_graph_raises(
    runtime_id: RuntimeId,
) -> None:
    graph = FakeGraph(error=RuntimeError("secret provider detail"))
    adapter = LangGraphRuntimeAdapter(runtime_id, FakeGraphFactory(graph))
    prepared = asyncio.run(adapter.prepare(make_invocation(runtime_id)))

    events = asyncio.run(collect_events(adapter, prepared))

    assert len(events) == 1
    assert events[0].event_type == ExecutionEventType.ATTEMPT_FAILED
    assert events[0].payload["code"] == "langgraph_execution_failed"
    assert "secret provider detail" not in str(events[0].payload)


def test_execute_emits_failure_for_invalid_handle(
    runtime_id: RuntimeId,
) -> None:
    prepared = PreparedExecution(
        execution_id=cast(ExecutionId, "execution-test"),
        runtime_id=runtime_id,
        handle=object(),
    )
    adapter = LangGraphRuntimeAdapter(runtime_id, FakeGraphFactory(FakeGraph()))

    events = asyncio.run(collect_events(adapter, prepared))

    assert len(events) == 1
    assert events[0].event_type == ExecutionEventType.ATTEMPT_FAILED
    assert events[0].payload["code"] == "invalid_prepared_execution"


def test_execute_emits_failure_for_runtime_mismatch(
    runtime_id: RuntimeId,
) -> None:
    prepared = PreparedExecution(
        execution_id=cast(ExecutionId, "execution-test"),
        runtime_id=cast(RuntimeId, "another-runtime"),
        handle=object(),
    )
    adapter = LangGraphRuntimeAdapter(runtime_id, FakeGraphFactory(FakeGraph()))

    events = asyncio.run(collect_events(adapter, prepared))

    assert len(events) == 1
    assert events[0].event_type == ExecutionEventType.ATTEMPT_FAILED
    assert events[0].payload["code"] == "runtime_mismatch"


def test_cancel_is_explicitly_unsupported(
    runtime_id: RuntimeId,
) -> None:
    adapter = LangGraphRuntimeAdapter(runtime_id, FakeGraphFactory(FakeGraph()))
    prepared = PreparedExecution(
        execution_id=cast(ExecutionId, "execution-test"),
        runtime_id=runtime_id,
        handle=object(),
    )

    with pytest.raises(NotImplementedError, match="not supported"):
        asyncio.run(adapter.cancel(prepared))


def test_cleanup_is_safe_for_prepared_execution(
    runtime_id: RuntimeId,
) -> None:
    adapter = LangGraphRuntimeAdapter(runtime_id, FakeGraphFactory(FakeGraph()))
    prepared = PreparedExecution(
        execution_id=cast(ExecutionId, "execution-test"),
        runtime_id=runtime_id,
        handle=object(),
    )

    asyncio.run(adapter.cleanup(prepared))


def test_prepare_closes_graph_if_prepared_execution_construction_fails(
    runtime_id: RuntimeId,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import icm_platform.infrastructure.runtimes.langgraph.adapter as adapter_module

    graph = FakeGraph()
    adapter = LangGraphRuntimeAdapter(runtime_id, FakeGraphFactory(graph))
    original_error = RuntimeError("Prepared execution construction failed.")

    def fail_construction(**kwargs: object) -> None:
        raise original_error

    monkeypatch.setattr(
        adapter_module,
        "PreparedExecution",
        fail_construction,
    )

    with pytest.raises(
        RuntimeError,
        match="Prepared execution construction failed",
    ) as exc_info:
        asyncio.run(adapter.prepare(make_invocation(runtime_id)))

    assert exc_info.value is original_error
    assert graph.close_calls == 1
