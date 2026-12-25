"""Application service for capturing immutable workspace snapshots."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from hashlib import sha256
from pathlib import Path
from typing import Protocol

from icm_platform.domain.primitives import (
    AgentId,
    Timestamp,
    WorkspaceId,
    WorkspaceSnapshotId,
)
from icm_platform.domain.workspaces import (
    Workspace,
    WorkspaceSnapshot,
    WorkspaceSnapshotFile,
    WorkspaceStatus,
)


class DiscoveredWorkspace(Protocol):
    """Read-only workspace discovery result."""

    @property
    def root(self) -> Path: ...

    @property
    def files(self) -> tuple[Path, ...]: ...


class WorkspaceRepository(Protocol):
    """Persistence operations required for workspace snapshot capture."""

    def get_workspace(self, workspace_id: WorkspaceId) -> Workspace | None: ...

    def list_snapshots(
        self,
        workspace_id: WorkspaceId,
    ) -> tuple[WorkspaceSnapshot, ...]: ...

    def save_snapshot(self, snapshot: WorkspaceSnapshot) -> None: ...


class WorkspaceDiscoveryReader(Protocol):
    """Discovers the files belonging to a workspace."""

    def discover(self, root: Path) -> DiscoveredWorkspace: ...


class WorkspaceFileReader(Protocol):
    """Reads workspace file contents as bytes."""

    def read_bytes(self, path: Path) -> bytes: ...


class WorkspaceContentStorage(Protocol):
    """Stores immutable file content and returns its storage reference."""

    def store(self, content: bytes) -> str: ...


class UnitOfWork(Protocol):
    """Provides a transaction boundary for repository operations."""

    def __call__(self) -> AbstractContextManager[None]: ...


class WorkspaceSnapshotCaptureApplicationService:
    """Capture a workspace's current files as an immutable snapshot."""

    def __init__(
        self,
        *,
        repository: WorkspaceRepository,
        discovery_reader: WorkspaceDiscoveryReader,
        file_reader: WorkspaceFileReader,
        content_storage: WorkspaceContentStorage,
        unit_of_work: UnitOfWork,
        id_factory: Callable[[], WorkspaceSnapshotId],
        clock: Callable[[], Timestamp],
    ) -> None:
        self._repository = repository
        self._discovery_reader = discovery_reader
        self._file_reader = file_reader
        self._content_storage = content_storage
        self._unit_of_work = unit_of_work
        self._id_factory = id_factory
        self._clock = clock

    def _require_active_workspace(self, workspace_id: WorkspaceId) -> Workspace:
        workspace = self._repository.get_workspace(workspace_id)

        if workspace is None:
            raise ValueError(f"Workspace not found: {workspace_id}")

        if workspace.status is WorkspaceStatus.ARCHIVED:
            raise ValueError(f"Workspace is archived: {workspace_id}")

        return workspace

    def capture(
        self,
        workspace_id: WorkspaceId,
        workspace_root: Path,
        created_by: AgentId | None = None,
    ) -> WorkspaceSnapshot:
        """Capture every discovered file and persist its snapshot manifest."""

        # Preflight: reject missing or archived workspaces before doing any
        # filesystem work or writing content blobs.
        with self._unit_of_work():
            self._require_active_workspace(workspace_id)

        root = workspace_root.resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Workspace root must be a directory.")

        discovery = self._discovery_reader.discover(root)
        discovered_root = discovery.root.resolve(strict=True)

        if discovered_root != root:
            raise ValueError("Discovery returned a different workspace root.")

        files_to_capture = self._read_discovered_files(root, discovery.files)

        # Filesystem reads and blob storage remain outside database transactions.
        manifest = [
            self._store_file(relative_path, content)
            for relative_path, content in files_to_capture
        ]
        manifest.sort(key=lambda entry: entry.path)

        # Final validation: workspace status may have changed during capture.
        with self._unit_of_work():
            self._require_active_workspace(workspace_id)

            snapshots = self._repository.list_snapshots(workspace_id)
            version = (
                max(
                    (snapshot.version for snapshot in snapshots),
                    default=0,
                )
                + 1
            )

            snapshot = WorkspaceSnapshot(
                id=self._id_factory(),
                workspace_id=workspace_id,
                version=version,
                content_digest=self._manifest_digest(manifest),
                created_at=self._clock(),
                created_by=created_by,
                files=tuple(manifest),
            )

            self._repository.save_snapshot(snapshot)
            return snapshot

    def _store_file(
        self,
        relative_path: str,
        content: bytes,
    ) -> WorkspaceSnapshotFile:
        """Store file bytes and construct their immutable manifest entry."""
        content_digest = sha256(content).hexdigest()
        storage_ref = self._content_storage.store(content)

        return WorkspaceSnapshotFile(
            path=relative_path,
            content_digest=content_digest,
            size_bytes=len(content),
            storage_ref=storage_ref,
        )

    def _read_discovered_files(
        self,
        root: Path,
        paths: Sequence[Path],
    ) -> list[tuple[str, bytes]]:
        """Validate discovered paths and read their contents."""
        captured: list[tuple[str, bytes]] = []
        seen_paths: set[str] = set()

        for discovered_path in paths:
            candidate = (
                discovered_path
                if discovered_path.is_absolute()
                else root / discovered_path
            )

            try:
                relative = candidate.resolve(strict=False).relative_to(root)
            except ValueError as error:
                raise ValueError(
                    f"Discovered file is outside workspace: {discovered_path}"
                ) from error

            try:
                lexical_relative = candidate.relative_to(root)
            except ValueError as error:
                raise ValueError(
                    f"Discovered file is outside workspace: {discovered_path}"
                ) from error

            current = root
            for part in lexical_relative.parts:
                current = current / part
                if current.is_symlink():
                    raise ValueError(
                        f"Discovered workspace file uses a symlink: {discovered_path}"
                    )

            if candidate.exists() and not candidate.is_file():
                raise ValueError(
                    f"Discovered workspace path is not a regular file: "
                    f"{discovered_path}"
                )

            relative_path = relative.as_posix()
            if relative_path in seen_paths:
                raise ValueError(
                    f"Duplicate discovered workspace path: {relative_path}"
                )
            seen_paths.add(relative_path)

            content = self._file_reader.read_bytes(candidate)
            if not isinstance(content, bytes):
                raise TypeError("Workspace file reader must return bytes.")

            captured.append((relative_path, content))

        return captured

    @staticmethod
    def _manifest_digest(
        manifest: Sequence[WorkspaceSnapshotFile],
    ) -> str:
        """Hash a deterministic, unambiguous encoding of the file manifest."""
        hasher = sha256()

        for entry in sorted(manifest, key=lambda item: item.path):
            path_bytes = entry.path.encode("utf-8")
            hasher.update(len(path_bytes).to_bytes(8, byteorder="big"))
            hasher.update(path_bytes)
            hasher.update(bytes.fromhex(entry.content_digest))
            hasher.update(entry.size_bytes.to_bytes(8, byteorder="big"))

        return hasher.hexdigest()
