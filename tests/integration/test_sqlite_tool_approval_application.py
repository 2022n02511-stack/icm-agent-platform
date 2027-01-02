"""Integration tests for SQLite-backed tool approval authorization."""

from datetime import UTC, datetime, timedelta

import pytest

from icm_platform.application.execution_lifecycle import (
    ExecutionLifecycleApplicationService,
)
from icm_platform.application.tool_approval import (
    ToolApprovalApplicationService,
)
from icm_platform.domain.events.models import ExecutionEventType
from icm_platform.domain.executions import ExecutionRequest, WorkspaceCapture
from icm_platform.domain.identities import Principal, PrincipalType
from icm_platform.domain.primitives import (
    AgentRevisionId,
    ApprovalRequestId,
    CorrelationId,
    EventId,
    ExecutionAttemptId,
    ExecutionId,
    ModelConfigSnapshotId,
    PrincipalId,
    RuntimeId,
    RuntimeRevisionId,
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
    ToolDefinition,
    ToolInvocation,
    ToolInvocationReservation,
    ToolInvocationSnapshot,
    ToolInvocationStatus,
)
from icm_platform.domain.workspaces import Workspace, WorkspaceSnapshot
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories import (
    tool_approval_requests as approvals,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_approver_designations as designations,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_reconciliations as reconciliations,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_reservations as reservations,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_snapshots as invocation_snapshots,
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
from icm_platform.infrastructure.persistence.repositories.identities import (
    SQLiteIdentityRepository,
)
from icm_platform.infrastructure.persistence.repositories.tools import (
    SQLiteToolRepository,
)
from icm_platform.infrastructure.persistence.repositories.workspaces import (
    SQLiteWorkspaceRepository,
)
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork

INITIATOR_ID = PrincipalId("principal-initiator")
APPROVER_ID = PrincipalId("principal-approver")
WORKSPACE_ID = WorkspaceId("workspace-approval")
SNAPSHOT_ID = WorkspaceSnapshotId("snapshot-approval")
EXECUTION_ID = ExecutionId("execution-approval")
ATTEMPT_ID = ExecutionAttemptId("attempt-approval")
INVOCATION_ID = ToolInvocationId("invocation-approval")
APPROVAL_ID = ApprovalRequestId("approval-approval")
TOOL_ID = ToolId("tool-approval")

CREATED_AT = datetime(2026, 12, 30, 10, tzinfo=UTC)
STARTED_AT = CREATED_AT + timedelta(seconds=1)
APPROVED_AT = CREATED_AT + timedelta(minutes=1)


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "tool-approval.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repositories(database):
    provider = database.connection_provider

    return {
        "executions": SQLiteExecutionRepository(provider),
        "attempts": SQLiteExecutionAttemptRepository(provider),
        "events": SQLiteExecutionEventRepository(provider),
        "reservations": reservations.SQLiteToolInvocationReservationRepository(
            provider
        ),
        "reconciliations": (
            reconciliations.SQLiteToolInvocationReconciliationRepository(provider)
        ),
        "approvals": approvals.SQLiteToolApprovalRequestRepository(provider),
        "invocation_snapshots": (
            invocation_snapshots.SQLiteToolInvocationSnapshotRepository(provider)
        ),
        "identities": SQLiteIdentityRepository(provider),
        "workspaces": SQLiteWorkspaceRepository(provider),
        "designations": (
            designations.SQLiteToolApproverDesignationRepository(provider)
        ),
        "tools": SQLiteToolRepository(provider),
    }


@pytest.fixture
def lifecycle(database, repositories):
    return ExecutionLifecycleApplicationService(
        execution_repository=repositories["executions"],
        attempt_repository=repositories["attempts"],
        event_repository=repositories["events"],
        tool_invocation_reservation_repository=repositories["reservations"],
        tool_invocation_reconciliation_repository=repositories["reconciliations"],
        tool_invocation_snapshot_repository=repositories["invocation_snapshots"],
        tool_approval_request_repository=repositories["approvals"],
        unit_of_work=SQLiteUnitOfWork(database),
    )


@pytest.fixture
def approval_service(database, repositories, lifecycle):
    return ToolApprovalApplicationService(
        lifecycle=lifecycle,
        approval_requests=repositories["approvals"],
        executions=repositories["executions"],
        principals=repositories["identities"],
        workspace_snapshots=repositories["workspaces"],
        approver_designations=repositories["designations"],
        unit_of_work=SQLiteUnitOfWork(database),
    )


@pytest.fixture
def pending_approval(database, repositories, lifecycle):
    """Persist a running execution, workspace, designation, and pending approval."""
    workspace = Workspace(
        id=WORKSPACE_ID,
        founding_owner_principal_id=INITIATOR_ID,
        created_at=CREATED_AT,
    )
    workspace_snapshot = WorkspaceSnapshot(
        id=SNAPSHOT_ID,
        workspace_id=WORKSPACE_ID,
        version=1,
        content_digest="a" * 64,
        created_at=CREATED_AT,
    )

    initiator = Principal(
        id=INITIATOR_ID,
        type=PrincipalType.HUMAN,
        created_at=CREATED_AT,
    )
    approver = Principal(
        id=APPROVER_ID,
        type=PrincipalType.HUMAN,
        created_at=CREATED_AT,
    )

    designation = ToolApproverDesignation(
        id="designation-approval",
        workspace_id=WORKSPACE_ID,
        principal_id=APPROVER_ID,
        designated_by_principal_id=INITIATOR_ID,
        designated_at=CREATED_AT,
    )

    tool = ToolDefinition(
        id=TOOL_ID,
        name="File Writer",
        description="Writes content to an authorized workspace.",
        operations=("write",),
        approval_required_operations=("write",),
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["identities"].save_principal(initiator)
        repositories["identities"].save_principal(approver)
        repositories["workspaces"].save_workspace(workspace)
        repositories["workspaces"].save_snapshot(workspace_snapshot)
        repositories["tools"].save(tool)
        repositories["designations"].create(designation)

    request = ExecutionRequest(
        agent_revision_id=AgentRevisionId("agent-revision-approval"),
        task_revision_id=TaskRevisionId("task-revision-approval"),
        runtime_id=RuntimeId("runtime-approval"),
        runtime_revision_id=RuntimeRevisionId("runtime-revision-approval"),
        model_config_snapshot_id=ModelConfigSnapshotId("model-config-approval"),
        workspace_capture=WorkspaceCapture(snapshot_id=SNAPSHOT_ID),
        input={"prompt": "Run the approved operation"},
    )

    lifecycle.create_and_start(
        EXECUTION_ID,
        INITIATOR_ID,
        request,
        ATTEMPT_ID,
        EventId("event-approval-started"),
        CREATED_AT,
        STARTED_AT,
    )

    invocation = ToolInvocation(
        execution_id=EXECUTION_ID,
        tool_id=TOOL_ID,
        operation="write",
        arguments={"content": "example"},
    )
    reservation = ToolInvocationReservation(
        id=INVOCATION_ID,
        execution_id=EXECUTION_ID,
        attempt_id=ATTEMPT_ID,
        correlation_id=CorrelationId("correlation-approval"),
        status=ToolInvocationStatus.RESERVED,
    )
    invocation_snapshot = ToolInvocationSnapshot(
        invocation_id=INVOCATION_ID,
        execution_id=EXECUTION_ID,
        attempt_id=ATTEMPT_ID,
        storage_ref="encrypted-invocation-content",
        encryption_key_ref="credential://invocation-key",
        format_version=1,
        created_at=STARTED_AT,
    )
    approval_request = ToolApprovalRequest(
        id=APPROVAL_ID,
        invocation_id=INVOCATION_ID,
        execution_id=EXECUTION_ID,
        attempt_id=ATTEMPT_ID,
        tool_id=TOOL_ID,
        operation="write",
        requested_by_principal_id=INITIATOR_ID,
        created_at=STARTED_AT,
        expires_at=CREATED_AT + timedelta(hours=1),
    )

    lifecycle.reserve_tool_invocation_for_approval(
        EXECUTION_ID,
        ATTEMPT_ID,
        invocation,
        reservation,
        invocation_snapshot,
        approval_request,
        EventId("event-approval-tool-call"),
        EventId("event-approval-requested"),
    )

    return approval_request


def test_designated_human_can_resolve_persisted_approval(
    database,
    repositories,
    approval_service,
    pending_approval,
):
    event = approval_service.resolve(
        request_id=APPROVAL_ID,
        decision=ToolApprovalStatus.APPROVED,
        resolver_principal_id=APPROVER_ID,
        resolved_at=APPROVED_AT,
        event_id=EventId("event-approval-resolved"),
    )

    assert event.event_type.value == "human_approval_resolved"

    with SQLiteUnitOfWork(database)():
        restored_request = repositories["approvals"].get(APPROVAL_ID)
        restored_events = repositories["events"].list_by_execution(EXECUTION_ID)

    assert restored_request is not None
    assert restored_request.status == ToolApprovalStatus.APPROVED
    assert restored_request.resolved_by_principal_id == APPROVER_ID
    assert restored_request.resolved_at == APPROVED_AT

    assert restored_events[-1] == event
    assert event.sequence == 4


def test_revoked_workspace_designation_cannot_resolve_approval(
    database,
    repositories,
    approval_service,
    pending_approval,
):
    with SQLiteUnitOfWork(database)(write=True):
        designation = repositories["designations"].get_active(
            WORKSPACE_ID,
            APPROVER_ID,
        )
        assert designation is not None

        repositories["designations"].revoke(
            designation.revoke(
                INITIATOR_ID,
                APPROVED_AT - timedelta(seconds=1),
            )
        )

    with pytest.raises(PermissionError, match="not a designated approver"):
        approval_service.resolve(
            request_id=APPROVAL_ID,
            decision=ToolApprovalStatus.APPROVED,
            resolver_principal_id=APPROVER_ID,
            resolved_at=APPROVED_AT,
            event_id=EventId("event-revoked-approval"),
        )

    with SQLiteUnitOfWork(database)():
        restored_request = repositories["approvals"].get(APPROVAL_ID)
        restored_events = repositories["events"].list_by_execution(EXECUTION_ID)

    assert restored_request is not None
    assert restored_request.status == ToolApprovalStatus.PENDING
    assert restored_request.resolved_by_principal_id is None
    assert restored_events[-1].event_type.value == "human_approval_requested"


def test_execution_initiator_cannot_approve_own_request_even_when_designated(
    database,
    repositories,
    approval_service,
    pending_approval,
):
    self_designation = ToolApproverDesignation(
        id="designation-self-approval",
        workspace_id=WORKSPACE_ID,
        principal_id=INITIATOR_ID,
        designated_by_principal_id=APPROVER_ID,
        designated_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)(write=True):
        repositories["designations"].create(self_designation)

    with pytest.raises(ValueError):
        approval_service.resolve(
            request_id=APPROVAL_ID,
            decision=ToolApprovalStatus.APPROVED,
            resolver_principal_id=INITIATOR_ID,
            resolved_at=APPROVED_AT,
            event_id=EventId("event-self-approval"),
        )

    with SQLiteUnitOfWork(database)():
        restored_request = repositories["approvals"].get(APPROVAL_ID)
        restored_events = repositories["events"].list_by_execution(EXECUTION_ID)

    assert restored_request is not None
    assert restored_request.status == ToolApprovalStatus.PENDING
    assert restored_request.resolved_by_principal_id is None
    assert restored_events[-1].event_type.value == "human_approval_requested"


def test_pending_approval_can_expire(
    database,
    repositories,
    approval_service,
    pending_approval,
):
    expired_at = CREATED_AT + timedelta(hours=1)

    event = approval_service.expire(
        request_id=APPROVAL_ID,
        expired_at=expired_at,
        event_id=EventId("event-approval-expired"),
    )

    with SQLiteUnitOfWork(database)():
        restored = repositories["approvals"].get(APPROVAL_ID)
        events = repositories["events"].list_by_execution(EXECUTION_ID)

    assert restored is not None
    assert restored.status == ToolApprovalStatus.EXPIRED
    assert restored.resolved_at == expired_at
    assert restored.resolved_by_principal_id is None
    assert events[-1] == event
    assert event.payload["resolution_source"] == "expiry"


def test_approval_cannot_expire_before_deadline(
    database,
    repositories,
    approval_service,
    pending_approval,
):
    with pytest.raises(ValueError, match="has not reached its expiry"):
        approval_service.expire(
            request_id=APPROVAL_ID,
            expired_at=APPROVED_AT,
            event_id=EventId("event-premature-expiry"),
        )

    with SQLiteUnitOfWork(database)():
        restored = repositories["approvals"].get(APPROVAL_ID)
        events = repositories["events"].list_by_execution(EXECUTION_ID)

    assert restored is not None
    assert restored.status == ToolApprovalStatus.PENDING
    assert events[-1].event_type.value == "human_approval_requested"


def test_execution_initiator_can_cancel_pending_approval(
    database,
    repositories,
    approval_service,
    pending_approval,
):
    event = approval_service.cancel(
        request_id=APPROVAL_ID,
        cancelled_by_principal_id=INITIATOR_ID,
        cancelled_at=APPROVED_AT,
        event_id=EventId("event-approval-cancelled"),
    )

    with SQLiteUnitOfWork(database)():
        restored = repositories["approvals"].get(APPROVAL_ID)
        events = repositories["events"].list_by_execution(EXECUTION_ID)

    assert restored is not None
    assert restored.status == ToolApprovalStatus.CANCELLED
    assert restored.resolved_at == APPROVED_AT
    assert restored.resolved_by_principal_id is None
    assert events[-1] == event
    assert event.payload["resolution_source"] == "cancellation"
    assert event.payload["cancelled_by_principal_id"] == str(INITIATOR_ID)


def test_non_initiator_cannot_cancel_pending_approval(
    database,
    repositories,
    approval_service,
    pending_approval,
):
    with pytest.raises(PermissionError, match="execution initiator"):
        approval_service.cancel(
            request_id=APPROVAL_ID,
            cancelled_by_principal_id=APPROVER_ID,
            cancelled_at=APPROVED_AT,
            event_id=EventId("event-unauthorized-cancellation"),
        )

    with SQLiteUnitOfWork(database)():
        restored = repositories["approvals"].get(APPROVAL_ID)
        events = repositories["events"].list_by_execution(EXECUTION_ID)

    assert restored is not None
    assert restored.status == ToolApprovalStatus.PENDING
    assert events[-1].event_type.value == "human_approval_requested"


def test_approval_cannot_be_cancelled_at_expiry_deadline(
    database,
    repositories,
    approval_service,
    pending_approval,
):
    with pytest.raises(ValueError, match="Approval request has expired"):
        approval_service.cancel(
            request_id=APPROVAL_ID,
            cancelled_by_principal_id=INITIATOR_ID,
            cancelled_at=CREATED_AT + timedelta(hours=1),
            event_id=EventId("event-cancel-at-expiry"),
        )

    with SQLiteUnitOfWork(database)():
        restored = repositories["approvals"].get(APPROVAL_ID)

    assert restored is not None
    assert restored.status == ToolApprovalStatus.PENDING


def test_approval_transition_and_audit_event_roll_back_together(
    database,
    repositories,
    approval_service,
    pending_approval,
    monkeypatch,
):
    def fail_save(event):
        raise RuntimeError("Simulated audit persistence failure.")

    monkeypatch.setattr(repositories["events"], "save", fail_save)

    with pytest.raises(RuntimeError, match="audit persistence failure"):
        approval_service.cancel(
            request_id=APPROVAL_ID,
            cancelled_by_principal_id=INITIATOR_ID,
            cancelled_at=APPROVED_AT,
            event_id=EventId("event-rollback-cancellation"),
        )

    with SQLiteUnitOfWork(database)():
        restored = repositories["approvals"].get(APPROVAL_ID)
        events = repositories["events"].list_by_execution(EXECUTION_ID)

    assert restored is not None
    assert restored.status == ToolApprovalStatus.PENDING
    assert restored.resolved_at is None
    assert events[-1].event_type.value == "human_approval_requested"

def test_approval_reservation_persists_all_records_and_events(
    database,
    repositories,
    pending_approval,
):
    with SQLiteUnitOfWork(database)():
        reservation = repositories["reservations"].get(INVOCATION_ID)
        snapshot = repositories["invocation_snapshots"].get(INVOCATION_ID)
        approval = repositories["approvals"].get(APPROVAL_ID)
        events = repositories["events"].list_by_execution(EXECUTION_ID)

    assert reservation is not None
    assert reservation.status == ToolInvocationStatus.RESERVED
    assert reservation.execution_id == EXECUTION_ID
    assert reservation.attempt_id == ATTEMPT_ID

    assert snapshot is not None
    assert snapshot.invocation_id == INVOCATION_ID
    assert snapshot.execution_id == EXECUTION_ID
    assert snapshot.attempt_id == ATTEMPT_ID
    assert snapshot.storage_ref == "encrypted-invocation-content"

    assert approval is not None
    assert approval.status == ToolApprovalStatus.PENDING
    assert approval.invocation_id == INVOCATION_ID

    assert len(events) == 3
    assert events[-2].event_type == ExecutionEventType.TOOL_CALL
    assert events[-1].event_type == ExecutionEventType.HUMAN_APPROVAL_REQUESTED

def test_approval_reservation_rolls_back_all_records_on_audit_failure(
    database,
    repositories,
    lifecycle,
    pending_approval,
    monkeypatch,
):
    invocation_id = ToolInvocationId("invocation-rollback")
    approval_id = ApprovalRequestId("approval-rollback")

    invocation = ToolInvocation(
        execution_id=EXECUTION_ID,
        tool_id=TOOL_ID,
        operation="write",
        arguments={"content": "rollback test"},
    )
    reservation = ToolInvocationReservation(
        id=invocation_id,
        execution_id=EXECUTION_ID,
        attempt_id=ATTEMPT_ID,
        correlation_id=CorrelationId("correlation-rollback"),
        status=ToolInvocationStatus.RESERVED,
    )
    snapshot = ToolInvocationSnapshot(
        invocation_id=invocation_id,
        execution_id=EXECUTION_ID,
        attempt_id=ATTEMPT_ID,
        storage_ref="encrypted-rollback-content",
        encryption_key_ref="credential://invocation-key",
        format_version=1,
        created_at=STARTED_AT,
    )
    approval_request = ToolApprovalRequest(
        id=approval_id,
        invocation_id=invocation_id,
        execution_id=EXECUTION_ID,
        attempt_id=ATTEMPT_ID,
        tool_id=TOOL_ID,
        operation="write",
        requested_by_principal_id=INITIATOR_ID,
        created_at=STARTED_AT,
        expires_at=CREATED_AT + timedelta(hours=1),
    )

    original_save = repositories["events"].save

    def fail_approval_event(event):
        if event.event_type.value == "human_approval_requested":
            raise RuntimeError("Simulated approval audit failure.")
        original_save(event)

    monkeypatch.setattr(repositories["events"], "save", fail_approval_event)

    with pytest.raises(RuntimeError, match="approval audit failure"):
        lifecycle.reserve_tool_invocation_for_approval(
            EXECUTION_ID,
            ATTEMPT_ID,
            invocation,
            reservation,
            snapshot,
            approval_request,
            EventId("event-rollback-tool-call"),
            EventId("event-rollback-approval"),
        )

    with SQLiteUnitOfWork(database)():
        persisted_reservation = repositories["reservations"].get(invocation_id)
        persisted_snapshot = repositories["invocation_snapshots"].get(invocation_id)
        persisted_approval = repositories["approvals"].get(approval_id)
        events = repositories["events"].list_by_execution(EXECUTION_ID)

    assert persisted_reservation is None
    assert persisted_snapshot is None
    assert persisted_approval is None

    assert len(events) == 3
    assert events[-1].event_type.value == "human_approval_requested"