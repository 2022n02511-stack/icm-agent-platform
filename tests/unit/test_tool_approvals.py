"""Tests for tool approval request lifecycle invariants."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.primitives import (
    ApprovalRequestId,
    ExecutionAttemptId,
    ExecutionId,
    PrincipalId,
    ToolId,
    ToolInvocationId,
)
from icm_platform.domain.tools import (
    ToolApprovalRequest,
    ToolApprovalStatus,
)

CREATED_AT = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
EXPIRES_AT = datetime(2026, 12, 30, 13, 0, tzinfo=UTC)
RESOLVED_AT = datetime(2026, 12, 30, 12, 30, tzinfo=UTC)

REQUESTER = PrincipalId("principal-requester")
APPROVER = PrincipalId("principal-approver")


def make_approval(**overrides: object) -> ToolApprovalRequest:
    values: dict[str, object] = {
        "id": ApprovalRequestId("approval-1"),
        "invocation_id": ToolInvocationId("invocation-1"),
        "execution_id": ExecutionId("execution-1"),
        "attempt_id": ExecutionAttemptId("attempt-1"),
        "tool_id": ToolId("filesystem"),
        "operation": "read",
        "requested_by_principal_id": REQUESTER,
        "created_at": CREATED_AT,
        "expires_at": EXPIRES_AT,
    }
    values.update(overrides)
    return ToolApprovalRequest(**values)


def test_approval_request_starts_pending() -> None:
    approval = make_approval()

    assert approval.status is ToolApprovalStatus.PENDING
    assert approval.resolved_by_principal_id is None
    assert approval.resolved_at is None


def test_pending_request_can_be_approved_by_another_principal() -> None:
    approval = make_approval().approve(APPROVER, RESOLVED_AT)

    assert approval.status is ToolApprovalStatus.APPROVED
    assert approval.resolved_by_principal_id == APPROVER
    assert approval.resolved_at == RESOLVED_AT


def test_pending_request_can_be_rejected_by_another_principal() -> None:
    approval = make_approval().reject(APPROVER, RESOLVED_AT)

    assert approval.status is ToolApprovalStatus.REJECTED
    assert approval.resolved_by_principal_id == APPROVER
    assert approval.resolved_at == RESOLVED_AT


@pytest.mark.parametrize("transition", ["approve", "reject"])
def test_requester_cannot_resolve_own_request(transition: str) -> None:
    approval = make_approval()

    with pytest.raises(ValueError, match="cannot approve their own"):
        getattr(approval, transition)(REQUESTER, RESOLVED_AT)


@pytest.mark.parametrize("transition", ["approve", "reject"])
def test_resolved_request_cannot_be_resolved_again(transition: str) -> None:
    approval = make_approval().approve(APPROVER, RESOLVED_AT)

    with pytest.raises(ValueError, match="Only pending"):
        getattr(approval, transition)(
            PrincipalId("another-principal"),
            RESOLVED_AT,
        )


def test_request_can_expire_after_deadline() -> None:
    expired_at = EXPIRES_AT.replace(minute=1)
    approval = make_approval().expire(expired_at)

    assert approval.status is ToolApprovalStatus.EXPIRED
    assert approval.resolved_at == expired_at
    assert approval.resolved_by_principal_id is None


def test_request_cannot_expire_before_deadline() -> None:
    with pytest.raises(ValueError, match="has not reached its expiry"):
        make_approval().expire(RESOLVED_AT)


def test_request_without_expiry_cannot_be_expired() -> None:
    approval = make_approval(expires_at=None)

    with pytest.raises(ValueError, match="has not reached its expiry"):
        approval.expire(RESOLVED_AT)


def test_expired_request_cannot_be_approved() -> None:
    approval = make_approval().expire(EXPIRES_AT.replace(minute=1))

    with pytest.raises(ValueError, match="Only pending"):
        approval.approve(APPROVER, EXPIRES_AT.replace(minute=2))


def test_request_can_be_cancelled() -> None:
    approval = make_approval().cancel(RESOLVED_AT)

    assert approval.status is ToolApprovalStatus.CANCELLED
    assert approval.resolved_at == RESOLVED_AT
    assert approval.resolved_by_principal_id is None


def test_cancelled_request_cannot_be_resolved() -> None:
    approval = make_approval().cancel(RESOLVED_AT)

    with pytest.raises(ValueError, match="Only pending"):
        approval.approve(APPROVER, EXPIRES_AT)


@pytest.mark.parametrize(
    "overrides",
    [
        {
            "status": ToolApprovalStatus.PENDING,
            "resolved_at": RESOLVED_AT,
        },
        {
            "status": ToolApprovalStatus.APPROVED,
            "resolved_at": RESOLVED_AT,
        },
        {
            "status": ToolApprovalStatus.APPROVED,
            "resolved_by_principal_id": APPROVER,
        },
        {
            "status": ToolApprovalStatus.REJECTED,
            "resolved_by_principal_id": REQUESTER,
            "resolved_at": RESOLVED_AT,
        },
        {
            "status": ToolApprovalStatus.EXPIRED,
            "resolved_by_principal_id": APPROVER,
            "resolved_at": RESOLVED_AT,
        },
        {
            "status": ToolApprovalStatus.CANCELLED,
        },
    ],
)
def test_invalid_lifecycle_combinations_are_rejected(
    overrides: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        make_approval(**overrides)


def test_expiry_must_follow_creation() -> None:
    with pytest.raises(ValidationError, match="expiry must be after creation"):
        make_approval(expires_at=CREATED_AT)


def test_operation_must_not_be_blank() -> None:
    with pytest.raises(ValidationError, match="Approval operation"):
        make_approval(operation="   ")


def test_expired_request_requires_deadline() -> None:
    data = make_approval().model_dump()
    data.update(
        status=ToolApprovalStatus.EXPIRED,
        expires_at=None,
        resolved_at=RESOLVED_AT,
    )

    with pytest.raises(ValidationError, match="expiry deadline"):
        ToolApprovalRequest.model_validate(data)


def test_expired_request_cannot_resolve_before_deadline() -> None:
    data = make_approval().model_dump()
    data.update(
        status=ToolApprovalStatus.EXPIRED,
        resolved_at=RESOLVED_AT,
    )

    with pytest.raises(ValidationError, match="before its deadline"):
        ToolApprovalRequest.model_validate(data)


def test_cancelled_request_cannot_resolve_at_expiry_deadline() -> None:
    data = make_approval().model_dump()
    data.update(
        status=ToolApprovalStatus.CANCELLED,
        resolved_at=EXPIRES_AT,
    )

    with pytest.raises(ValidationError, match="cannot be cancelled"):
        ToolApprovalRequest.model_validate(data)


def test_operation_is_normalized() -> None:
    data = make_approval().model_dump()
    data["operation"] = "  read  "

    approval = ToolApprovalRequest.model_validate(data)

    assert approval.operation == "read"


def test_transition_rejects_naive_timestamp() -> None:
    from datetime import datetime

    with pytest.raises(ValidationError):
        make_approval().approve(
            APPROVER,
            datetime(2026, 12, 30, 12, 30),
        )
