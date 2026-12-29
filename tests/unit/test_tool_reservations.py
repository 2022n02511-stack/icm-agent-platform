"""Tests for tool invocation reservation domain models."""

import pytest
from pydantic import ValidationError

from icm_platform.domain.tools import (
    ToolInvocationReservation,
    ToolInvocationStatus,
)


def make_reservation(**overrides: object) -> ToolInvocationReservation:
    values: dict[str, object] = {
        "id": "invocation-1",
        "execution_id": "execution-1",
        "attempt_id": "attempt-1",
        "correlation_id": "correlation-1",
        "status": ToolInvocationStatus.RESERVED,
    }
    values.update(overrides)
    return ToolInvocationReservation(**values)


def test_reservation_accepts_reserved_status() -> None:
    reservation = make_reservation()

    assert reservation.status == ToolInvocationStatus.RESERVED


@pytest.mark.parametrize(
    "status",
    [ToolInvocationStatus.SUCCEEDED, ToolInvocationStatus.FAILED],
)
def test_reservation_accepts_terminal_status(
    status: ToolInvocationStatus,
) -> None:
    reservation = make_reservation(status=status)

    assert reservation.status == status


@pytest.mark.parametrize(
    "field",
    ["id", "execution_id", "attempt_id", "correlation_id"],
)
def test_reservation_rejects_invalid_identifiers(field: str) -> None:
    with pytest.raises(ValidationError):
        make_reservation(**{field: "   "})


def test_reservation_is_frozen() -> None:
    reservation = make_reservation()

    with pytest.raises(ValidationError):
        reservation.status = ToolInvocationStatus.SUCCEEDED  # type: ignore[misc]
