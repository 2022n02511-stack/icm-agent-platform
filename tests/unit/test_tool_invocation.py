"""Tests for execution-scoped tool invocation."""

from datetime import UTC, datetime, timedelta

import pytest

from icm_platform.application.tool_authorization import ToolAuthorizationResult
from icm_platform.application.tool_invocation import (
    ExecutionScopedToolInvoker,
    ToolApprovalPending,
)
from icm_platform.domain.agents import AgentRevision
from icm_platform.domain.events import ExecutionEventType
from icm_platform.domain.executions.policy import ExecutionPolicy
from icm_platform.domain.primitives import (
    ApprovalRequestId,
    CorrelationId,
    EventId,
    FrozenObject,
    PrincipalId,
    ToolInvocationId,
    thaw_json,
)
from icm_platform.domain.runtimes import RuntimeEvent
from icm_platform.domain.tools import (
    AuthorizationDecision,
    AuthorizationOutcome,
    ToolApprovalRequest,
    ToolDefinition,
    ToolInvocation,
    ToolInvocationReservation,
    ToolInvocationStatus,
)

CREATED_AT = datetime(2026, 12, 28, tzinfo=UTC)


class FakeGateway:
    """Gateway that records invocations and optionally fails."""

    def __init__(
        self,
        error: Exception | None = None,
        outcome: AuthorizationOutcome = AuthorizationOutcome.ALLOW,
    ) -> None:
        self.error = error
        self.outcome = outcome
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
                outcome=self.outcome,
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
        self.approval_reservations: list[tuple] = []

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

    def reserve_tool_invocation_for_approval(
        self,
        execution_id: str,
        attempt_id: str,
        invocation: ToolInvocation,
        reservation: ToolInvocationReservation,
        snapshot: object,
        approval_request: ToolApprovalRequest,
        tool_call_event_id: EventId,
        approval_event_id: EventId,
    ) -> None:
        self.approval_reservations.append(
            (
                execution_id,
                attempt_id,
                invocation,
                reservation,
                snapshot,
                approval_request,
                tool_call_event_id,
                approval_event_id,
            )
        )


class FakeSnapshotService:
    """Snapshot service that records invocation snapshots."""

    def __init__(self) -> None:
        self.invocations: list[tuple] = []
        self.snapshot = object()

    def create(
        self,
        invocation: ToolInvocation,
        invocation_id: ToolInvocationId,
        attempt_id: str,
        created_at: datetime,
    ) -> object:
        self.invocations.append((invocation, invocation_id, attempt_id, created_at))
        return self.snapshot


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
    snapshot_service: FakeSnapshotService | None = None,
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
        initiated_by_principal_id=PrincipalId("principal-1"),
        execution_policy=ExecutionPolicy(),
        snapshot_service=snapshot_service,
        approval_request_id_factory=lambda: ApprovalRequestId("approval-1"),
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


def test_returns_pending_approval_without_dispatching_tool() -> None:
    gateway = FakeGateway(outcome=AuthorizationOutcome.APPROVAL_REQUIRED)
    lifecycle = FakeLifecycle()
    snapshot_service = FakeSnapshotService()
    invoker = make_invoker(gateway, lifecycle, snapshot_service)

    invocation = make_invocation()

    result = invoker.invoke(invocation)

    assert isinstance(result, ToolApprovalPending)
    assert result.approval_request_id == "approval-1"
    assert result.invocation_id == "tool-invocation-1"
    assert result.expires_at == CREATED_AT + timedelta(hours=1)

    assert gateway.invocations == []
    assert lifecycle.events == []
    assert len(snapshot_service.invocations) == 1
    assert len(lifecycle.approval_reservations) == 1

    (
        execution_id,
        attempt_id,
        reserved_invocation,
        reservation,
        snapshot,
        approval_request,
        tool_call_event_id,
        approval_event_id,
    ) = lifecycle.approval_reservations[0]

    assert execution_id == "execution-1"
    assert attempt_id == "attempt-1"
    assert reserved_invocation == invocation
    assert reservation.id == result.invocation_id
    assert snapshot is snapshot_service.snapshot

    assert approval_request.id == result.approval_request_id
    assert approval_request.invocation_id == reservation.id
    assert approval_request.requested_by_principal_id == "principal-1"
    assert approval_request.status.value == "pending"
    assert approval_request.expires_at == result.expires_at

    assert tool_call_event_id != approval_event_id
