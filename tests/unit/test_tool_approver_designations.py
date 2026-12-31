"""Tests for workspace-scoped tool approver designations."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.primitives import PrincipalId, WorkspaceId
from icm_platform.domain.tools.approver_designations import (
    ToolApproverDesignation,
)

DESIGNATED_AT = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
REVOKED_AT = datetime(2026, 12, 30, 12, 30, tzinfo=UTC)

APPROVER = PrincipalId("principal-approver")
DESIGNATOR = PrincipalId("principal-designator")
REVOKER = PrincipalId("principal-revoker")


def make_designation(**overrides: object) -> ToolApproverDesignation:
    values: dict[str, object] = {
        "id": "designation-1",
        "workspace_id": WorkspaceId("workspace-1"),
        "principal_id": APPROVER,
        "designated_by_principal_id": DESIGNATOR,
        "designated_at": DESIGNATED_AT,
    }
    values.update(overrides)
    return ToolApproverDesignation(**values)


def test_designation_starts_active() -> None:
    designation = make_designation()

    assert designation.revoked_at is None
    assert designation.revoked_by_principal_id is None


def test_designation_can_be_revoked() -> None:
    designation = make_designation().revoke(REVOKER, REVOKED_AT)

    assert designation.revoked_at == REVOKED_AT
    assert designation.revoked_by_principal_id == REVOKER


def test_revocation_preserves_original_designation() -> None:
    original = make_designation()

    revoked = original.revoke(REVOKER, REVOKED_AT)

    assert original.revoked_at is None
    assert original.revoked_by_principal_id is None
    assert revoked.revoked_at == REVOKED_AT


def test_designation_cannot_be_revoked_before_creation() -> None:
    with pytest.raises(ValueError, match="before it was created"):
        make_designation().revoke(REVOKER, DESIGNATED_AT.replace(hour=11, minute=59))


def test_already_revoked_designation_cannot_be_revoked_again() -> None:
    designation = make_designation().revoke(REVOKER, REVOKED_AT)

    with pytest.raises(ValueError, match="already revoked"):
        designation.revoke(
            PrincipalId("another-principal"),
            REVOKED_AT.replace(minute=45),
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"revoked_at": REVOKED_AT},
        {"revoked_by_principal_id": REVOKER},
    ],
)
def test_revocation_metadata_must_be_set_together(
    overrides: dict[str, object],
) -> None:
    with pytest.raises(ValidationError, match="must be set together"):
        make_designation(**overrides)


def test_designation_is_frozen() -> None:
    designation = make_designation()

    with pytest.raises(ValidationError):
        designation.principal_id = PrincipalId("another-principal")  # type: ignore[misc]
