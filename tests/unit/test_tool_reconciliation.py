"""Tests for tool invocation reconciliation domain models."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.tools import (
    ToolInvocationReconciliation,
    ToolInvocationStatus,
)


def make_reconciliation(**overrides: object) -> ToolInvocationReconciliation:
    values: dict[str, object] = {
        "reservation_id": "invocation-1",
        "status": ToolInvocationStatus.SUCCEEDED,
        "reconciled_at": datetime(2026, 12, 29, tzinfo=UTC),
    }
    values.update(overrides)
    return ToolInvocationReconciliation(**values)


@pytest.mark.parametrize(
    "status",
    [ToolInvocationStatus.SUCCEEDED, ToolInvocationStatus.FAILED],
)
def test_reconciliation_accepts_terminal_status(
    status: ToolInvocationStatus,
) -> None:
    reconciliation = make_reconciliation(status=status)

    assert reconciliation.status == status


def test_reconciliation_rejects_reserved_status() -> None:
    with pytest.raises(ValidationError, match="terminal invocation status"):
        make_reconciliation(status=ToolInvocationStatus.RESERVED)


def test_reconciliation_rejects_invalid_reservation_id() -> None:
    with pytest.raises(ValidationError):
        make_reconciliation(reservation_id="   ")


def test_reconciliation_is_frozen() -> None:
    reconciliation = make_reconciliation()

    with pytest.raises(ValidationError):
        reconciliation.status = ToolInvocationStatus.FAILED  # type: ignore[misc]
