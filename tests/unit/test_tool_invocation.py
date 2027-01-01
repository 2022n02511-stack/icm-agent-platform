"""Tests for execution-scoped tool invocation."""

from datetime import UTC, datetime

import pytest

from icm_platform.application.tool_invocation import (
    ExecutionScopedToolInvoker,
)
from icm_platform.domain.agents import AgentRevision
from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.primitives import (
    CorrelationId,
    EventId,
    FrozenObject,
    ToolInvocationId,
    thaw_json,
)
from icm_platform.domain.runtimes import RuntimeEvent
from icm_platform.application.tool_authorization import ToolAuthorizationResult
from icm_platform.domain.tools import (
    AuthorizationDecision,
    AuthorizationOutcome,
    ToolDefinition,
)
from icm_platform.domain.tools import (
    AuthorizationDecision,
    AuthorizationOutcome,
    ToolDefinition,
    ToolInvocation,
    ToolInvocationReservation,
    ToolInvocationStatus,
)

CREATED_AT = datetime(2026, 12, 28, tzinfo=UTC)


class FakeGateway:
    """Gateway that records invocations and optionally fails."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.invocations: list[ToolInvocation] = []

    def evaluate(
        self,
        agent_revision: AgentRevision,
        invocation: ToolInvocation,
    ) -> ToolAuthorizationResult:
        return ToolAuthorizationResult(
            tool=ToolDefinition(
                id=invocation.tool_id,
                name="Filesystem",
                description="Test filesystem tool.",
                operations=(invocation.operation,),
            ),
            decision=AuthorizationDecision(
                outcome=AuthorizationOutcome.ALLOW,
                reason="Allowed by test gateway.",
            ),
        )

    def invoke(
        self,
        agent_revision: AgentRevision,
        invocation: ToolInvocation,
    ) -> FrozenObject:
        self.invocations.append(invocation)
        if self.error is not None:
            raise self.error
        return FrozenObject(())


class FakeLifecycle:
    """Lifecycle recorder for reserved tool invocation events."""

    def __init__(self, fail_on_call: int | None = None) -> None:
        self.events: list[tuple] = []
        self.fail_on_call = fail_on_call

    def _record(
        self,
        execution_id: str,
        attempt_id: str,
        event_id: EventId,
        runtime_event: RuntimeEvent,
    ) -> None:
        self.events.append((execution_id, attempt_id, event_id, runtime_event))
        if len(self.events) == self.fail_on_call:
            raise RuntimeError("Audit persistence failed.")

    def reserve_tool_invocation(
        self,
        execution_id: str,
        attempt_id: str,
        reservation: ToolInvocationReservation,
        event_id: EventId,
        runtime_event: RuntimeEvent,
    ) -> None:
        self._record(execution_id, attempt_id, event_id, runtime_event)

    def resolve_tool_invocation(
        self,
        execution_id: str,
        attempt_id: str,
        reservation_id: ToolInvocationId,
        status: ToolInvocationStatus,
        event_id: EventId,
        runtime_event: RuntimeEvent,
    ) -> None:
        self._record(execution_id, attempt_id, event_id, runtime_event)


def make_revision() -> AgentRevision:
    return AgentRevision(
        id="agent-revision-1",
        agent_id="agent-1",
        revision_number=1,
        name="Research Agent",
        runtime_id="langgraph",
        model_config_snapshot_id="model-config-1",
        configuration={},
        tool_grants=(),
        created_at=CREATED_AT,
    )


def make_invocation(
    execution_id: str = "execution-1",
) -> ToolInvocation:
    return ToolInvocation(
        execution_id=execution_id,
        tool_id="filesystem",
        operation="read",
        arguments={"path": "report.txt", "secret": "sensitive-value"},
    )


def make_invoker(
    gateway: FakeGateway,
    lifecycle: FakeLifecycle,
) -> ExecutionScopedToolInvoker:
    event_counter = iter(range(1, 10))
    invocation_counter = iter(range(1, 10))
    correlation_counter = iter(range(1, 10))

    return ExecutionScopedToolInvoker(
        execution_id="execution-1",
        attempt_id="attempt-1",
        agent_revision=make_revision(),
        gateway=gateway,
        lifecycle=lifecycle,
        event_id_factory=lambda: EventId(f"event-{next(event_counter)}"),
        invocation_id_factory=lambda: ToolInvocationId(
            f"tool-invocation-{next(invocation_counter)}"
        ),
        correlation_id_factory=lambda: CorrelationId(
            f"correlation-{next(correlation_counter)}"
        ),
        clock=lambda: CREATED_AT,
    )


def test_records_tool_call_and_result_around_dispatch() -> None:
    gateway = FakeGateway()
    lifecycle = FakeLifecycle()
    invoker = make_invoker(gateway, lifecycle)
    invocation = make_invocation()

    result = invoker.invoke(invocation)

    assert result == FrozenObject(())
    assert gateway.invocations == [invocation]
    assert len(lifecycle.events) == 2

    call_event = lifecycle.events[0][3]
    result_event = lifecycle.events[1][3]

    assert call_event.event_type == ExecutionEventType.TOOL_CALL
    assert result_event.event_type == ExecutionEventType.TOOL_RESULT
    assert thaw_json(result_event.payload) == {
        "tool_id": "filesystem",
        "operation": "read",
        "status": "succeeded",
    }

    call_payload = thaw_json(call_event.payload)
    result_payload = thaw_json(result_event.payload)

    assert call_payload == {
        "tool_id": "filesystem",
        "operation": "read",
    }
    assert result_payload == {
        "tool_id": "filesystem",
        "operation": "read",
        "status": "succeeded",
    }
    assert "report.txt" not in str(call_payload)
    assert "sensitive-value" not in str(call_payload)


def test_rejects_invocation_from_another_execution() -> None:
    gateway = FakeGateway()
    lifecycle = FakeLifecycle()
    invoker = make_invoker(gateway, lifecycle)

    with pytest.raises(ValueError, match="different execution"):
        invoker.invoke(make_invocation("another-execution"))

    assert gateway.invocations == []
    assert lifecycle.events == []


def test_records_failed_result_and_reraises_gateway_error() -> None:
    gateway_error = RuntimeError("Tool failed with sensitive information.")
    gateway = FakeGateway(error=gateway_error)
    lifecycle = FakeLifecycle()
    invoker = make_invoker(gateway, lifecycle)

    with pytest.raises(RuntimeError) as exc_info:
        invoker.invoke(make_invocation())

    assert exc_info.value is gateway_error
    assert len(lifecycle.events) == 2

    result_event = lifecycle.events[1][3]

    assert result_event.event_type == ExecutionEventType.TOOL_RESULT
    payload = thaw_json(result_event.payload)
    assert payload["status"] == "failed"
    assert payload["error_type"] == "RuntimeError"
    assert "sensitive" not in str(payload)


def test_preserves_gateway_error_when_failure_audit_also_fails() -> None:
    gateway_error = RuntimeError("Original tool failure.")
    gateway = FakeGateway(error=gateway_error)
    lifecycle = FakeLifecycle(fail_on_call=2)
    invoker = make_invoker(gateway, lifecycle)

    with pytest.raises(RuntimeError) as exc_info:
        invoker.invoke(make_invocation())

    assert exc_info.value is gateway_error
    assert any(
        "Resolving the failed tool invocation also failed" in note
        for note in getattr(gateway_error, "__notes__", [])
    )


def test_tool_call_audit_failure_prevents_dispatch() -> None:
    gateway = FakeGateway()
    lifecycle = FakeLifecycle(fail_on_call=1)
    invoker = make_invoker(gateway, lifecycle)

    with pytest.raises(RuntimeError, match="Audit persistence failed"):
        invoker.invoke(make_invocation())

    assert gateway.invocations == []
