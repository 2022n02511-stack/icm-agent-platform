"""Tests for workspace identity, membership, and snapshots."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.workspaces import (
    Workspace,
    WorkspaceMembership,
    WorkspaceRole,
    WorkspaceSnapshot,
    WorkspaceStatus,
)

CREATED_AT = datetime(2026, 12, 24, tzinfo=UTC)


def make_membership(**overrides: object) -> WorkspaceMembership:
    values: dict[str, object] = {
        "id": "membership-1",
        "workspace_id": "workspace-1",
        "agent_id": "agent-1",
        "role": WorkspaceRole.EDITOR,
        "created_at": CREATED_AT,
        "updated_at": CREATED_AT,
    }
    values.update(overrides)
    return WorkspaceMembership.model_validate(values)


def make_snapshot(**overrides: object) -> WorkspaceSnapshot:
    values: dict[str, object] = {
        "id": "snapshot-1",
        "workspace_id": "workspace-1",
        "version": 1,
        "content_digest": "a" * 64,
        "created_at": CREATED_AT,
        "created_by": "agent-1",
    }
    values.update(overrides)
    return WorkspaceSnapshot.model_validate(values)


def test_workspace_has_stable_identity_and_default_status() -> None:
    workspace = Workspace(
        id="workspace-1",
        created_at=CREATED_AT,
    )

    assert workspace.id == "workspace-1"
    assert workspace.status is WorkspaceStatus.ACTIVE


def test_workspace_is_frozen() -> None:
    workspace = Workspace(
        id="workspace-1",
        created_at=CREATED_AT,
    )

    with pytest.raises(ValidationError):
        workspace.status = WorkspaceStatus.ARCHIVED  # type: ignore[misc]


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        (WorkspaceRole.OWNER, "owner"),
        (WorkspaceRole.EDITOR, "editor"),
        (WorkspaceRole.VIEWER, "viewer"),
    ],
)
def test_workspace_membership_preserves_role(
    role: WorkspaceRole,
    expected: str,
) -> None:
    membership = make_membership(role=role)

    assert membership.role.value == expected
    assert membership.workspace_id == "workspace-1"
    assert membership.agent_id == "agent-1"


def test_workspace_membership_normalizes_id() -> None:
    membership = make_membership(id="  membership-1  ")

    assert membership.id == "membership-1"


def test_workspace_membership_rejects_empty_id() -> None:
    with pytest.raises(ValidationError, match="Membership ID"):
        make_membership(id="   ")


def test_workspace_membership_is_frozen() -> None:
    membership = make_membership()

    with pytest.raises(ValidationError):
        membership.role = WorkspaceRole.VIEWER  # type: ignore[misc]


def test_workspace_snapshot_preserves_metadata() -> None:
    snapshot = make_snapshot()

    assert snapshot.id == "snapshot-1"
    assert snapshot.workspace_id == "workspace-1"
    assert snapshot.version == 1
    assert snapshot.content_digest == "a" * 64
    assert snapshot.created_by == "agent-1"


def test_workspace_snapshot_allows_platform_creation() -> None:
    snapshot = make_snapshot(created_by=None)

    assert snapshot.created_by is None


def test_workspace_snapshot_rejects_non_positive_version() -> None:
    with pytest.raises(ValidationError):
        make_snapshot(version=0)


@pytest.mark.parametrize(
    "digest",
    [
        "invalid",
        "A" * 64,
        "g" * 64,
        "a" * 63,
        "a" * 65,
    ],
)
def test_workspace_snapshot_rejects_invalid_digest(digest: str) -> None:
    with pytest.raises(ValidationError):
        make_snapshot(content_digest=digest)


def test_workspace_snapshot_is_frozen() -> None:
    snapshot = make_snapshot()

    with pytest.raises(ValidationError):
        snapshot.version = 2  # type: ignore[misc]
