from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from icm_platform.application.workspace_materialization import (
    WorkspaceMaterializationApplicationService,
)
from icm_platform.domain.workspaces import (
    WorkspaceSnapshot,
    WorkspaceSnapshotFile,
)
from icm_platform.infrastructure.storage.filesystem import (
    FilesystemContentStorage,
)
from icm_platform.infrastructure.workspaces.materialization import (
    FilesystemWorkspaceMaterializer,
)


def manifest_digest(files: tuple[WorkspaceSnapshotFile, ...]) -> str:
    hasher = sha256()

    for entry in sorted(files, key=lambda item: item.path):
        path_bytes = entry.path.encode("utf-8")
        hasher.update(len(path_bytes).to_bytes(8, byteorder="big"))
        hasher.update(path_bytes)
        hasher.update(bytes.fromhex(entry.content_digest))
        hasher.update(entry.size_bytes.to_bytes(8, byteorder="big"))

    return hasher.hexdigest()


def test_materializes_snapshot_using_real_filesystem_components(
    tmp_path: Path,
) -> None:
    content_storage = FilesystemContentStorage(tmp_path / "content")
    materializer = FilesystemWorkspaceMaterializer()
    service = WorkspaceMaterializationApplicationService(
        content_reader=content_storage,
        file_materializer=materializer,
    )

    contents = {
        "AGENTS.md": b"# Workspace instructions\n",
        "stages/01-research/CONTEXT.md": b"# Research stage\n",
        "references/guide.md": b"Reference material\n",
    }

    manifest = tuple(
        WorkspaceSnapshotFile(
            path=path,
            content_digest=sha256(content).hexdigest(),
            size_bytes=len(content),
            storage_ref=content_storage.store(content),
        )
        for path, content in contents.items()
    )

    snapshot = WorkspaceSnapshot(
        id="snapshot-1",
        workspace_id="workspace-1",
        version=1,
        content_digest=manifest_digest(manifest),
        created_at=datetime.now(UTC),
        files=manifest,
    )

    destination = tmp_path / "materialized-workspace"

    result = service.materialize(snapshot, destination)

    assert result == destination
    assert destination.is_dir()

    for relative_path, expected_content in contents.items():
        materialized_file = destination / relative_path
        assert materialized_file.is_file()
        assert materialized_file.read_bytes() == expected_content

    actual_files = {
        path.relative_to(destination).as_posix()
        for path in destination.rglob("*")
        if path.is_file()
    }
    assert actual_files == set(contents)
