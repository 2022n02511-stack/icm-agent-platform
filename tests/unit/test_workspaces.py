"""Tests for workspace identity, membership, and snapshots."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from icm_platform.domain.primitives import PrincipalId
from icm_platform.domain.workspaces import (
    HumanWorkspaceMembership,
    HumanWorkspaceMembershipStatus,
    HumanWorkspaceRole,
    Workspace,
    WorkspaceMembership,
    WorkspaceRole,
    WorkspaceSnapshot,
    WorkspaceSnapshotFile,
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


def make_human_membership(
    **overrides: object,
) -> HumanWorkspaceMembership:
    values: dict[str, object] = {
        "id": "human-membership-1",
        "workspace_id": "workspace-1",
        "principal_id": "principal-1",
        "role": HumanWorkspaceRole.EDITOR,
        "created_at": CREATED_AT,
        "updated_at": CREATED_AT,
    }
    values.update(overrides)
    return HumanWorkspaceMembership.model_validate(values)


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
        founding_owner_principal_id=PrincipalId("principal-1"),
        created_at=CREATED_AT,
    )

    assert workspace.id == "workspace-1"
    assert workspace.status is WorkspaceStatus.ACTIVE


def test_workspace_is_frozen() -> None:
    workspace = Workspace(
        id="workspace-1",
        founding_owner_principal_id=PrincipalId("principal-1"),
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


def make_snapshot_file(**overrides: object) -> WorkspaceSnapshotFile:
    values: dict[str, object] = {
        "path": "references/conventions.md",
        "content_digest": "a" * 64,
        "size_bytes": 128,
        "storage_ref": "sha256:" + "a" * 64,
    }
    values.update(overrides)
    return WorkspaceSnapshotFile.model_validate(values)


def test_workspace_snapshot_file_preserves_content_reference() -> None:
    file = make_snapshot_file()

    assert file.path == "references/conventions.md"
    assert file.content_digest == "a" * 64
    assert file.size_bytes == 128
    assert file.storage_ref == "sha256:" + "a" * 64


@pytest.mark.parametrize(
    "path",
    [
        "",
        "   ",
        "/etc/passwd",
        "../outside.txt",
        "references/../../outside.txt",
        "./relative.txt",
        "references/./file.md",
        "references//file.md",
        "C:\\outside.txt",
    ],
)
def test_workspace_snapshot_file_rejects_unsafe_paths(path: str) -> None:
    with pytest.raises(ValidationError):
        make_snapshot_file(path=path)


def test_workspace_snapshot_file_normalizes_path_whitespace() -> None:
    file = make_snapshot_file(path="  references/file.md  ")

    assert file.path == "references/file.md"


@pytest.mark.parametrize(
    "digest",
    ["", "A" * 64, "g" * 64, "a" * 63, "a" * 65],
)
def test_workspace_snapshot_file_rejects_invalid_digest(digest: str) -> None:
    with pytest.raises(ValidationError):
        make_snapshot_file(content_digest=digest)


@pytest.mark.parametrize("size", [-1, -100])
def test_workspace_snapshot_file_rejects_negative_size(size: int) -> None:
    with pytest.raises(ValidationError):
        make_snapshot_file(size_bytes=size)


def test_workspace_snapshot_file_accepts_empty_content() -> None:
    file = make_snapshot_file(size_bytes=0)

    assert file.size_bytes == 0


def test_workspace_snapshot_file_normalizes_storage_reference() -> None:
    file = make_snapshot_file(storage_ref="  sha256:" + "a" * 64 + "  ")

    assert file.storage_ref == "sha256:" + "a" * 64


def test_workspace_snapshot_file_rejects_empty_storage_reference() -> None:
    with pytest.raises(ValidationError):
        make_snapshot_file(storage_ref="   ")


def test_workspace_snapshot_file_is_frozen() -> None:
    file = make_snapshot_file()

    with pytest.raises(ValidationError):
        file.path = "changed.md"  # type: ignore[misc]


def test_workspace_snapshot_file_rejects_null_byte_path() -> None:
    with pytest.raises(ValidationError):
        make_snapshot_file(path="references/file\x00.md")


@pytest.mark.parametrize(
    "path",
    [
        "C:outside.txt",
        "//server/share/file.txt",
        "references/../outside.txt",
    ],
)
def test_workspace_snapshot_file_rejects_platform_specific_or_traversal_paths(
    path: str,
) -> None:
    with pytest.raises(ValidationError):
        make_snapshot_file(path=path)


def test_workspace_snapshot_file_accepts_nested_relative_path() -> None:
    file = make_snapshot_file(path="references/guides/setup/installation.md")

    assert file.path == "references/guides/setup/installation.md"


def test_workspace_snapshot_defaults_to_empty_manifest() -> None:
    snapshot = make_snapshot()

    assert snapshot.files == ()


def test_workspace_snapshot_preserves_manifest_entries() -> None:
    first = make_snapshot_file(path="references/a.md")
    second = make_snapshot_file(path="references/b.md")

    snapshot = make_snapshot(files=(first, second))

    assert snapshot.files == (first, second)


def test_workspace_snapshot_orders_manifest_by_path() -> None:
    first = make_snapshot_file(path="references/a.md")
    second = make_snapshot_file(path="references/b.md")

    snapshot = make_snapshot(files=(second, first))

    assert tuple(file.path for file in snapshot.files) == (
        "references/a.md",
        "references/b.md",
    )


def test_workspace_snapshot_rejects_duplicate_manifest_paths() -> None:
    first = make_snapshot_file(path="references/a.md")
    duplicate = make_snapshot_file(
        path="references/a.md",
        content_digest="b" * 64,
        storage_ref="sha256:" + "b" * 64,
    )

    with pytest.raises(ValidationError, match="duplicate"):
        make_snapshot(files=(first, duplicate))


def test_workspace_snapshot_manifest_is_immutable() -> None:
    file = make_snapshot_file()
    snapshot = make_snapshot(files=(file,))

    with pytest.raises(ValidationError):
        snapshot.files = ()  # type: ignore[misc]


def test_human_workspace_membership_preserves_identity() -> None:
    membership = make_human_membership()

    assert membership.id == "human-membership-1"
    assert membership.workspace_id == "workspace-1"
    assert membership.principal_id == "principal-1"


def test_human_workspace_membership_defaults_to_active() -> None:
    membership = make_human_membership()

    assert membership.status is HumanWorkspaceMembershipStatus.ACTIVE


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        (HumanWorkspaceRole.OWNER, "owner"),
        (HumanWorkspaceRole.ADMIN, "admin"),
        (HumanWorkspaceRole.EDITOR, "editor"),
        (HumanWorkspaceRole.VIEWER, "viewer"),
    ],
)
def test_human_workspace_membership_preserves_role(
    role: HumanWorkspaceRole,
    expected: str,
) -> None:
    membership = make_human_membership(role=role)

    assert membership.role.value == expected


def test_human_workspace_membership_preserves_revoked_status() -> None:
    membership = make_human_membership(
        status=HumanWorkspaceMembershipStatus.REVOKED,
    )

    assert membership.status is HumanWorkspaceMembershipStatus.REVOKED


def test_human_workspace_membership_normalizes_id() -> None:
    membership = make_human_membership(id="  human-membership-1  ")

    assert membership.id == "human-membership-1"


def test_human_workspace_membership_rejects_empty_id() -> None:
    with pytest.raises(ValidationError, match="Human membership ID"):
        make_human_membership(id="   ")


def test_human_workspace_membership_is_frozen() -> None:
    membership = make_human_membership()

    with pytest.raises(ValidationError):
        membership.role = HumanWorkspaceRole.VIEWER  # type: ignore[misc]
