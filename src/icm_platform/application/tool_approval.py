"""Application service for authorized human tool-approval decisions."""

from contextlib import AbstractContextManager
from datetime import datetime
from typing import Protocol

from icm_platform.application.execution_lifecycle import (
    ExecutionLifecycleApplicationService,
)
from icm_platform.domain.events import ExecutionEvent
from icm_platform.domain.executions import Execution
from icm_platform.domain.identities import Principal, PrincipalStatus, PrincipalType
from icm_platform.domain.primitives import (
    ApprovalRequestId,
    EventId,
    ExecutionId,
    PrincipalId,
    WorkspaceId,
    WorkspaceSnapshotId,
)
from icm_platform.domain.tools import (
    ToolApprovalRequest,
    ToolApprovalStatus,
    ToolApproverDesignation,
)
from icm_platform.domain.workspaces import WorkspaceSnapshot


class ToolApprovalRequestRepository(Protocol):
    """Read persisted tool-approval requests."""

    def get(self, request_id: ApprovalRequestId) -> ToolApprovalRequest | None: ...


class ExecutionRepository(Protocol):
    """Read persisted executions."""

    def get(self, execution_id: ExecutionId) -> Execution | None: ...


class PrincipalRepository(Protocol):
    """Read access to platform principals."""

    def get_principal(self, principal_id: PrincipalId) -> Principal | None: ...


class ToolApproverDesignationRepository(Protocol):
    """Read access to active workspace-scoped approver designations."""

    def get_active(
        self,
        workspace_id: WorkspaceId,
        principal_id: PrincipalId,
    ) -> ToolApproverDesignation | None: ...


class WorkspaceSnapshotRepository(Protocol):
    """Read access to immutable workspace snapshots."""

    def get_snapshot(
        self,
        snapshot_id: WorkspaceSnapshotId,
    ) -> WorkspaceSnapshot | None: ...


class UnitOfWork(Protocol):
    """Transaction boundary for approval authorization and resolution."""

    def __call__(
        self,
        *,
        write: bool = False,
    ) -> AbstractContextManager[None]: ...


class ToolApprovalApplicationService:
    """Authorize and resolve human tool-approval decisions."""

    def __init__(
        self,
        *,
        lifecycle: ExecutionLifecycleApplicationService,
        approval_requests: ToolApprovalRequestRepository,
        executions: ExecutionRepository,
        principals: PrincipalRepository,
        workspace_snapshots: WorkspaceSnapshotRepository,
        approver_designations: ToolApproverDesignationRepository,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._lifecycle = lifecycle
        self._approval_requests = approval_requests
        self._executions = executions
        self._principals = principals
        self._workspace_snapshots = workspace_snapshots
        self._approver_designations = approver_designations
        self._unit_of_work = unit_of_work

    def resolve(
        self,
        *,
        request_id: ApprovalRequestId,
        decision: ToolApprovalStatus,
        resolver_principal_id: PrincipalId,
        resolved_at: datetime,
        event_id: EventId,
    ) -> ExecutionEvent:
        """Resolve a pending approval after verifying the designated approver."""
        if decision not in {
            ToolApprovalStatus.APPROVED,
            ToolApprovalStatus.REJECTED,
        }:
            raise ValueError("Human approval decision must be approved or rejected.")

        with self._unit_of_work(write=True):
            request = self._approval_requests.get(request_id)
            if request is None:
                raise ValueError("Approval request was not found.")

            execution = self._executions.get(request.execution_id)
            if execution is None:
                raise ValueError("Approval execution was not found.")

            snapshot_id = execution.request.workspace_capture.snapshot_id
            if snapshot_id is None:
                raise ValueError("Approval execution has no workspace snapshot.")

            snapshot = self._workspace_snapshots.get_snapshot(snapshot_id)
            if snapshot is None:
                raise ValueError("Approval workspace snapshot was not found.")

            principal = self._principals.get_principal(resolver_principal_id)
            if principal is None or principal.status != PrincipalStatus.ACTIVE:
                raise PermissionError("Approver principal is missing or inactive.")

            if principal.type != PrincipalType.HUMAN:
                raise PermissionError("Only human principals may resolve approvals.")

            designation = self._approver_designations.get_active(
                snapshot.workspace_id,
                resolver_principal_id,
            )
            if designation is None:
                raise PermissionError(
                    "Principal is not a designated approver for this workspace."
                )

            return self._lifecycle._resolve_tool_approval_in_transaction(
                request_id=request_id,
                decision=decision,
                resolver_principal_id=resolver_principal_id,
                resolved_at=resolved_at,
                event_id=event_id,
            )

    def expire(
        self,
        *,
        request_id: ApprovalRequestId,
        expired_at: datetime,
        event_id: EventId,
    ) -> ExecutionEvent:
        """Expire a pending approval once its deadline has passed."""
        with self._unit_of_work(write=True):
            return self._lifecycle._expire_tool_approval_in_transaction(
                request_id=request_id,
                expired_at=expired_at,
                event_id=event_id,
            )

    def cancel(
        self,
        *,
        request_id: ApprovalRequestId,
        cancelled_by_principal_id: PrincipalId,
        cancelled_at: datetime,
        event_id: EventId,
    ) -> ExecutionEvent:
        """Cancel a pending approval as its execution initiator."""
        with self._unit_of_work(write=True):
            return self._lifecycle._cancel_tool_approval_in_transaction(
                request_id=request_id,
                cancelled_by_principal_id=cancelled_by_principal_id,
                cancelled_at=cancelled_at,
                event_id=event_id,
            )
