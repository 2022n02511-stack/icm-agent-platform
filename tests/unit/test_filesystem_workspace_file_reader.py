"""Tests for secure filesystem workspace file reading."""

from pathlib import Path

import pytest

from icm_platform.infrastructure.workspaces.file_reader import (
    FilesystemWorkspaceFileReader,
)


@pytest.fixture
def reader() -> FilesystemWorkspaceFileReader:
    return FilesystemWorkspaceFileReader()


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    root.mkdir()
    return root


def test_reads_regular_file(reader, workspace):
    target = workspace / "CONTEXT.md"
    target.write_bytes(b"workspace context")

    assert reader.read_bytes(workspace, "CONTEXT.md") == b"workspace context"


def test_reads_file_in_nested_directory(reader, workspace):
    directory = workspace / "references"
    directory.mkdir()
    (directory / "guide.md").write_bytes(b"reference guide")

    assert reader.read_bytes(workspace, "references/guide.md") == b"reference guide"


def test_rejects_symlinked_file(reader, workspace, tmp_path):
    target = tmp_path / "outside.md"
    target.write_bytes(b"outside content")
    (workspace / "linked.md").symlink_to(target)

    with pytest.raises(OSError):
        reader.read_bytes(workspace, "linked.md")


def test_rejects_symlinked_directory(reader, workspace, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_bytes(b"outside content")
    (workspace / "linked").symlink_to(outside, target_is_directory=True)

    with pytest.raises(OSError):
        reader.read_bytes(workspace, "linked/secret.md")


def test_rejects_directory_as_file(reader, workspace):
    (workspace / "directory").mkdir()

    with pytest.raises((IsADirectoryError, ValueError)):
        reader.read_bytes(workspace, "directory")


@pytest.mark.parametrize(
    "relative_path",
    [
        "",
        ".",
        "../outside.md",
        "/etc/passwd",
        "references/../../outside.md",
        "references\\outside.md",
    ],
)
def test_rejects_invalid_relative_paths(reader, workspace, relative_path):
    with pytest.raises(ValueError, match="Invalid workspace-relative"):
        reader.read_bytes(workspace, relative_path)


def test_rejects_missing_file(reader, workspace):
    with pytest.raises(FileNotFoundError):
        reader.read_bytes(workspace, "missing.md")


def test_rejects_fifo_without_blocking(reader, workspace):
    import os

    fifo = workspace / "pipe"
    os.mkfifo(fifo)

    with pytest.raises(ValueError, match="not a regular file"):
        reader.read_bytes(workspace, "pipe")
