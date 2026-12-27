"""Application service for materializing immutable workspace snapshots."""

from __future__ import annotations

from collections.abc import Sequence
from hashlib import sha256
from pathlib import Path
from typing import Protocol

from icm_platform.domain.workspaces import (
    WorkspaceSnapshot,
    WorkspaceSnapshotFile,
)


class WorkspaceContentReader(Protocol):
    """Reads immutable content by storage reference."""

    def read(self, storage_ref: str) -> bytes:
        """Read and verify stored content."""


class WorkspaceFileMaterializer(Protocol):
    """Writes verified snapshot files into an isolated directory."""

    def materialize(
        self,
        files: Sequence[tuple[WorkspaceSnapshotFile, bytes]],
        destination: Path,
    ) -> Path:
        """Materialize files and return the destination root."""

    def cleanup(self, destination: Path) -> None:
        """Remove a workspace previously created by this materializer."""


class WorkspaceMaterializationApplicationService:
    """Materialize an immutable snapshot without accessing its source workspace."""

    def __init__(
        self,
        *,
        content_reader: WorkspaceContentReader,
        file_materializer: WorkspaceFileMaterializer,
    ) -> None:
        self._content_reader = content_reader
        self._file_materializer = file_materializer

    def materialize(
        self,
        snapshot: WorkspaceSnapshot,
        destination: Path,
    ) -> Path:
        """Verify snapshot integrity and materialize its files."""
        files: list[tuple[WorkspaceSnapshotFile, bytes]] = []

        for entry in snapshot.files:
            content = self._content_reader.read(entry.storage_ref)

            if not isinstance(content, bytes):
                raise TypeError("Workspace content reader must return bytes.")

            actual_digest = sha256(content).hexdigest()

            if actual_digest != entry.content_digest:
                raise ValueError(f"Snapshot file digest mismatch: {entry.path}")

            if len(content) != entry.size_bytes:
                raise ValueError(f"Snapshot file size mismatch: {entry.path}")

            files.append((entry, content))

        actual_manifest_digest = self._manifest_digest([entry for entry, _ in files])

        if actual_manifest_digest != snapshot.content_digest:
            raise ValueError("Workspace snapshot manifest digest mismatch.")

        return self._file_materializer.materialize(files, destination)

    @staticmethod
    def _manifest_digest(
        manifest: Sequence[WorkspaceSnapshotFile],
    ) -> str:
        """Calculate the deterministic workspace manifest digest."""
        hasher = sha256()

        for entry in sorted(manifest, key=lambda item: item.path):
            path_bytes = entry.path.encode("utf-8")
            hasher.update(len(path_bytes).to_bytes(8, byteorder="big"))
            hasher.update(path_bytes)
            hasher.update(bytes.fromhex(entry.content_digest))
            hasher.update(entry.size_bytes.to_bytes(8, byteorder="big"))

        return hasher.hexdigest()

    def cleanup(self, destination: Path) -> None:
        """Clean up a previously materialized workspace."""
        self._file_materializer.cleanup(destination)
