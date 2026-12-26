"""Tests for filesystem workspace materialization."""

from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest

from icm_platform.domain.workspaces import WorkspaceSnapshotFile
from icm_platform.infrastructure.workspaces.materialization import (
    FilesystemWorkspaceMaterializer,
)

CREATED_AT = datetime(2026, 12, 26, tzinfo=UTC)


def make_file(path: str, content: bytes = b"content") -> WorkspaceSnapshotFile:
    return WorkspaceSnapshotFile(
        path=path,
        content_digest=sha256(content).hexdigest(),
        size_bytes=len(content),
        storage_ref=f"sha256:{sha256(content).hexdigest()}",
    )


@pytest.fixture
def materializer() -> FilesystemWorkspaceMaterializer:
    return FilesystemWorkspaceMaterializer()


def test_materializes_files_and_nested_directories(
    materializer: FilesystemWorkspaceMaterializer,
    tmp_path: Path,
) -> None:
    destination = tmp_path / "execution-1"
    files = [
        (make_file("CONTEXT.md", b"context"), b"context"),
        (make_file("references/guide.md", b"guide"), b"guide"),
    ]

    result = materializer.materialize(files, destination)

    assert result == destination
    assert (destination / "CONTEXT.md").read_bytes() == b"context"
    assert (destination / "references/guide.md").read_bytes() == b"guide"


def test_materializes_empty_workspace(
    materializer: FilesystemWorkspaceMaterializer,
    tmp_path: Path,
) -> None:
    destination = tmp_path / "empty"

    result = materializer.materialize([], destination)

    assert result == destination
    assert destination.is_dir()
    assert list(destination.iterdir()) == []


def test_rejects_existing_destination(
    materializer: FilesystemWorkspaceMaterializer,
    tmp_path: Path,
) -> None:
    destination = tmp_path / "existing"
    destination.mkdir()

    with pytest.raises(FileExistsError):
        materializer.materialize([], destination)


def test_rejects_destination_symlink(
    materializer: FilesystemWorkspaceMaterializer,
    tmp_path: Path,
) -> None:
    actual = tmp_path / "actual"
    actual.mkdir()
    destination = tmp_path / "workspace-link"
    destination.symlink_to(actual, target_is_directory=True)

    with pytest.raises(FileExistsError):
        materializer.materialize([], destination)


def test_rejects_missing_destination_parent(
    materializer: FilesystemWorkspaceMaterializer,
    tmp_path: Path,
) -> None:
    destination = tmp_path / "missing" / "workspace"

    with pytest.raises(FileNotFoundError):
        materializer.materialize([], destination)


def test_rejects_file_directory_path_collision(
    materializer: FilesystemWorkspaceMaterializer,
    tmp_path: Path,
) -> None:
    files = [
        (make_file("references"), b"file"),
        (make_file("references/guide.md"), b"nested"),
    ]

    with pytest.raises(ValueError, match="collision"):
        materializer.materialize(files, tmp_path / "workspace")

    assert not (tmp_path / "workspace").exists()


def test_rejects_duplicate_paths(
    materializer: FilesystemWorkspaceMaterializer,
    tmp_path: Path,
) -> None:
    files = [
        (make_file("CONTEXT.md"), b"first"),
        (make_file("CONTEXT.md"), b"second"),
    ]

    with pytest.raises(ValueError, match="duplicate"):
        materializer.materialize(files, tmp_path / "workspace")


def test_cleans_temporary_directory_when_write_fails(
    materializer: FilesystemWorkspaceMaterializer,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_write_bytes = Path.write_bytes

    def fail_write(path: Path, content: bytes) -> int:
        if path.name == "CONTEXT.md":
            raise OSError("Disk write failed.")
        return original_write_bytes(path, content)

    monkeypatch.setattr(Path, "write_bytes", fail_write)

    with pytest.raises(OSError, match="Disk write failed"):
        materializer.materialize(
            [(make_file("CONTEXT.md"), b"content")],
            tmp_path / "workspace",
        )

    assert not (tmp_path / "workspace").exists()
    assert list(tmp_path.glob(".workspace-materialization-*")) == []


def test_does_not_overwrite_destination_created_during_materialization(
    materializer: FilesystemWorkspaceMaterializer,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    destination = tmp_path / "workspace"
    original_publish = FilesystemWorkspaceMaterializer._rename_noreplace

    def create_destination_before_publish(
        source: Path,
        target: Path,
    ) -> None:
        destination.mkdir()
        original_publish(source, target)

    monkeypatch.setattr(
        FilesystemWorkspaceMaterializer,
        "_rename_noreplace",
        staticmethod(create_destination_before_publish),
    )

    with pytest.raises(FileExistsError):
        materializer.materialize([], destination)

    assert destination.is_dir()
    assert list(destination.iterdir()) == []
