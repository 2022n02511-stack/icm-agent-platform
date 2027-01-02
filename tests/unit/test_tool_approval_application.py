from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest

from icm_platform.application.tool_approval import ToolApprovalApplicationService
from icm_platform.domain.executions import Execution, ExecutionRequest, WorkspaceCapture
from icm_platform.domain.identities import Principal, PrincipalStatus, PrincipalType
from icm_platform.domain.primitives import (
    AgentRevisionId,
    ApprovalRequestId,
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    ModelConfigSnapshotId,
    PrincipalId,
    RuntimeId,
    TaskRevisionId,
    ToolId,
    ToolInvocationId,
    WorkspaceId,
    WorkspaceSnapshotId,
)
from icm_platform.domain.tools import (
    ToolApprovalRequest,
    ToolApprovalStatus,
    ToolApproverDesignation,
)
from icm_platform.domain.workspaces import WorkspaceSnapshot

NOW = datetime(2026, 12, 31, tzinfo=UTC)
APPROVER_ID = PrincipalId("principal-approver")
REQUESTER_ID = PrincipalId("principal-requester")
WORKSPACE_ID = WorkspaceId("workspace-1")
SNAPSHOT_ID = WorkspaceSnapshotId("workspace-snapshot-1")
APPROVAL_ID = ApprovalRequestId("approval-1")
EXECUTION_ID = ExecutionId("execution-1")
_DEFAULT_PRINCIPAL = object()


class FakeApprovalRepository:
    def __init__(self, request: ToolApprovalRequest | None) -> None:
        self.request = request

    def get(self, request_id: ApprovalRequestId) -> ToolApprovalRequest | None:
        if self.request is not None and self.request.id == request_id:
            return self.request
        return None


class FakeExecutionRepository:
    def __init__(self, execution: Execution | None) -> None:
        self.execution = execution

    def get(self, execution_id: ExecutionId) -> Execution | None:
        if self.execution is not None and self.execution.id == execution_id:
            return self.execution
        return None


class FakePrincipalRepository:
    def __init__(self, principal: Principal | None) -> None:
        self.principal = principal

    def get_principal(self, principal_id: PrincipalId) -> Principal | None:
        if self.principal is not None and self.principal.id == principal_id:
            return self.principal
        return None


class FakeSnapshotRepository:
    def __init__(self, snapshot: WorkspaceSnapshot | None) -> None:
        self.snapshot = snapshot

    def get_snapshot(
        self,
        snapshot_id: WorkspaceSnapshotId,
    ) -> WorkspaceSnapshot | None:
        if self.snapshot is not None and self.snapshot.id == snapshot_id:
            return self.snapshot
        return None


class FakeDesignationRepository:
    def __init__(self, designation: ToolApproverDesignation | None) -> None:
        self.designation = designation
        self.requested_workspace_id: WorkspaceId | None = None

    def get_active(
        self,
        workspace_id: WorkspaceId,
        principal_id: PrincipalId,
    ) -> ToolApproverDesignation | None:
        self.requested_workspace_id = workspace_id
        if (
            self.designation is not None
            and self.designation.workspace_id == workspace_id
            and self.designation.principal_id == principal_id
            and self.designation.revoked_at is None
        ):
            return self.designation
        return None


class FakeLifecycle:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self.result = object()

    def _resolve_tool_approval_in_transaction(self, **kwargs):
        self.calls.append(kwargs)
        return self.result

    def _expire_tool_approval_in_transaction(self, **kwargs):
        self.calls.append(kwargs)
        return self.result

    def _cancel_tool_approval_in_transaction(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


class FakeUnitOfWork:
    def __init__(self) -> None:
        self.write_transactions = 0

    @contextmanager
    def __call__(self, *, write: bool = False) -> Iterator[None]:
        if write:
            self.write_transactions += 1
        yield


def make_request(snapshot_id: WorkspaceSnapshotId) -> ExecutionRequest:
    return ExecutionRequest(
        agent_revision_id=AgentRevisionId("agent-revision-1"),
        task_revision_id=TaskRevisionId("task-revision-1"),
        runtime_id=RuntimeId("runtime-1"),
        runtime_revision_id="runtime-revision-1",
        model_config_snapshot_id=ModelConfigSnapshotId("model-config-1"),
        workspace_capture=WorkspaceCapture(snapshot_id=snapshot_id),
        input={},
    )


def make_approval() -> ToolApprovalRequest:
    return ToolApprovalRequest(
        id=APPROVAL_ID,
        invocation_id=ToolInvocationId("invocation-1"),
        execution_id=EXECUTION_ID,
        attempt_id=ExecutionAttemptId("attempt-1"),
        tool_id=ToolId("tool-1"),
        operation="write",
        requested_by_principal_id=REQUESTER_ID,
        created_at=NOW,
    )


def make_execution() -> Execution:
    return Execution(
        id=EXECUTION_ID,
        initiated_by_principal_id=REQUESTER_ID,
        request=make_request(SNAPSHOT_ID),
        created_at=NOW,
    )


def make_snapshot() -> WorkspaceSnapshot:
    return WorkspaceSnapshot(
        id=SNAPSHOT_ID,
        workspace_id=WORKSPACE_ID,
        version=1,
        content_digest="a" * 64,
        created_at=NOW,
    )


def make_principal(
    *,
    principal_type: PrincipalType = PrincipalType.HUMAN,
    status: PrincipalStatus = PrincipalStatus.ACTIVE,
) -> Principal:
    return Principal(
        id=APPROVER_ID,
        type=principal_type,
        status=status,
        created_at=NOW,
    )


def make_designation(
    workspace_id: WorkspaceId = WORKSPACE_ID,
) -> ToolApproverDesignation:
    return ToolApproverDesignation(
        id="designation-1",
        workspace_id=workspace_id,
        principal_id=APPROVER_ID,
        designated_by_principal_id=REQUESTER_ID,
        designated_at=NOW,
    )


def make_service(
    *,
    request: ToolApprovalRequest | None = None,
    execution: Execution | None = None,
    snapshot: WorkspaceSnapshot | None = None,
    principal=_DEFAULT_PRINCIPAL,
    designation: ToolApproverDesignation | None = None,
):
    lifecycle = FakeLifecycle()
    unit_of_work = FakeUnitOfWork()
    designations = FakeDesignationRepository(designation)

    service = ToolApprovalApplicationService(
        lifecycle=lifecycle,
        approval_requests=FakeApprovalRepository(
            request if request is not None else make_approval()
        ),
        executions=FakeExecutionRepository(
            execution if execution is not None else make_execution()
        ),
        principals=FakePrincipalRepository(
            make_principal() if principal is _DEFAULT_PRINCIPAL else principal
        ),
        workspace_snapshots=FakeSnapshotRepository(
            snapshot if snapshot is not None else make_snapshot()
        ),
        approver_designations=designations,
        unit_of_work=unit_of_work,
    )
    return service, lifecycle, unit_of_work, designations


def test_authorized_human_approver_can_resolve() -> None:
    service, lifecycle, unit_of_work, designations = make_service(
        designation=make_designation()
    )

    result = service.resolve(
        request_id=APPROVAL_ID,
        decision=ToolApprovalStatus.APPROVED,
        resolver_principal_id=APPROVER_ID,
        resolved_at=NOW,
        event_id=EventId("event-resolved"),
    )

    assert result is lifecycle.result
    assert len(lifecycle.calls) == 1
    assert lifecycle.calls[0]["request_id"] == APPROVAL_ID
    assert lifecycle.calls[0]["decision"] == ToolApprovalStatus.APPROVED
    assert lifecycle.calls[0]["resolver_principal_id"] == APPROVER_ID
    assert unit_of_work.write_transactions == 1
    assert designations.requested_workspace_id == WORKSPACE_ID


@pytest.mark.parametrize(
    "principal",
    [
        None,
        make_principal(status=PrincipalStatus.DISABLED),
        make_principal(principal_type=PrincipalType.SERVICE),
    ],
    ids=["missing", "disabled", "service"],
)
def test_rejects_missing_or_ineligible_principal(principal) -> None:
    service, lifecycle, _, _ = make_service(
        principal=principal,
        designation=make_designation(),
    )

    with pytest.raises(PermissionError):
        service.resolve(
            request_id=APPROVAL_ID,
            decision=ToolApprovalStatus.APPROVED,
            resolver_principal_id=APPROVER_ID,
            resolved_at=NOW,
            event_id=EventId("event-resolved"),
        )

    assert lifecycle.calls == []


@pytest.mark.parametrize(
    "designation",
    [
        None,
        make_designation(WorkspaceId("workspace-other")),
        make_designation().revoke(
            PrincipalId("principal-revoker"),
            datetime(2026, 12, 31, 1, tzinfo=UTC),
        ),
    ],
    ids=["missing", "different-workspace", "revoked"],
)
def test_rejects_undesignated_approver(designation) -> None:
    service, lifecycle, _, _ = make_service(designation=designation)

    with pytest.raises(PermissionError, match="designated approver"):
        service.resolve(
            request_id=APPROVAL_ID,
            decision=ToolApprovalStatus.APPROVED,
            resolver_principal_id=APPROVER_ID,
            resolved_at=NOW,
            event_id=EventId("event-resolved"),
        )

    assert lifecycle.calls == []


def test_rejects_execution_without_workspace_snapshot() -> None:
    execution = make_execution().model_copy(
        update={
            "request": make_request(
                WorkspaceSnapshotId("workspace-snapshot-1")
            ).model_copy(
                update={
                    "workspace_capture": WorkspaceCapture(
                        failure_reason="Snapshot unavailable."
                    )
                }
            )
        }
    )
    service, lifecycle, _, _ = make_service(
        execution=execution,
        designation=make_designation(),
    )

    with pytest.raises(ValueError, match="no workspace snapshot"):
        service.resolve(
            request_id=APPROVAL_ID,
            decision=ToolApprovalStatus.APPROVED,
            resolver_principal_id=APPROVER_ID,
            resolved_at=NOW,
            event_id=EventId("event-resolved"),
        )

    assert lifecycle.calls == []


@pytest.mark.parametrize(
    "decision",
    [
        ToolApprovalStatus.PENDING,
        ToolApprovalStatus.EXPIRED,
        ToolApprovalStatus.CANCELLED,
    ],
)
def test_rejects_non_human_approval_decisions(decision) -> None:
    service, lifecycle, unit_of_work, _ = make_service(designation=make_designation())

    with pytest.raises(ValueError, match="must be approved or rejected"):
        service.resolve(
            request_id=APPROVAL_ID,
            decision=decision,
            resolver_principal_id=APPROVER_ID,
            resolved_at=NOW,
            event_id=EventId("event-resolved"),
        )

    assert lifecycle.calls == []
    assert unit_of_work.write_transactions == 0


def test_expire_delegates_to_lifecycle_in_write_transaction() -> None:
    service, lifecycle, unit_of_work, _ = make_service()

    result = service.expire(
        request_id=APPROVAL_ID,
        expired_at=NOW,
        event_id=EventId("event-expired"),
    )

    assert result is lifecycle.result
    assert lifecycle.calls == [
        {
            "request_id": APPROVAL_ID,
            "expired_at": NOW,
            "event_id": EventId("event-expired"),
        }
    ]
    assert unit_of_work.write_transactions == 1


def test_cancel_delegates_to_lifecycle_in_write_transaction() -> None:
    service, lifecycle, unit_of_work, _ = make_service()

    result = service.cancel(
        request_id=APPROVAL_ID,
        cancelled_by_principal_id=REQUESTER_ID,
        cancelled_at=NOW,
        event_id=EventId("event-cancelled"),
    )

    assert result is lifecycle.result
    assert lifecycle.calls == [
        {
            "request_id": APPROVAL_ID,
            "cancelled_by_principal_id": REQUESTER_ID,
            "cancelled_at": NOW,
            "event_id": EventId("event-cancelled"),
        }
    ]
    assert unit_of_work.write_transactions == 1
