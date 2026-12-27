"""Tests for workspace snapshot materialization."""

from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest

from icm_platform.application.workspace_materialization import (
    WorkspaceMaterializationApplicationService,
)
from icm_platform.domain.primitives import WorkspaceId, WorkspaceSnapshotId
from icm_platform.domain.workspaces import WorkspaceSnapshot, WorkspaceSnapshotFile

CREATED_AT = datetime(2026, 12, 26, tzinfo=UTC)


def digest(content: bytes) -> str:
    return sha256(content).hexdigest()


def manifest_digest(files: tuple[WorkspaceSnapshotFile, ...]) -> str:
    hasher = sha256()

    for entry in sorted(files, key=lambda item: item.path):
        path_bytes = entry.path.encode("utf-8")
        hasher.update(len(path_bytes).to_bytes(8, byteorder="big"))
        hasher.update(path_bytes)
        hasher.update(bytes.fromhex(entry.content_digest))
        hasher.update(entry.size_bytes.to_bytes(8, byteorder="big"))

    return hasher.hexdigest()


def make_snapshot(
    contents: dict[str, bytes],
) -> tuple[WorkspaceSnapshot, dict[str, bytes]]:
    files = tuple(
        WorkspaceSnapshotFile(
            path=path,
            content_digest=digest(content),
            size_bytes=len(content),
            storage_ref=f"sha256:{digest(content)}",
        )
        for path, content in contents.items()
    )

    snapshot = WorkspaceSnapshot(
        id=WorkspaceSnapshotId("snapshot-1"),
        workspace_id=WorkspaceId("workspace-1"),
        version=1,
        content_digest=manifest_digest(files),
        created_at=CREATED_AT,
        files=files,
    )

    return snapshot, {
        entry.storage_ref: content
        for entry, content in zip(files, contents.values(), strict=True)
    }


class FakeContentReader:
    def __init__(self, blobs: dict[str, bytes]) -> None:
        self.blobs = blobs
        self.read_references: list[str] = []

    def read(self, storage_ref: str) -> bytes:
        self.read_references.append(storage_ref)
        return self.blobs[storage_ref]


class FakeFileMaterializer:
    def __init__(self) -> None:
        self.files: list[tuple[WorkspaceSnapshotFile, bytes]] | None = None
        self.destination: Path | None = None
        self.cleanup_calls: list[Path] = []

    def materialize(
        self,
        files: list[tuple[WorkspaceSnapshotFile, bytes]]
        | tuple[tuple[WorkspaceSnapshotFile, bytes], ...],
        destination: Path,
    ) -> Path:
        self.files = list(files)
        self.destination = destination
        return destination

    def cleanup(self, destination: Path) -> None:
        self.cleanup_calls.append(destination)


@pytest.fixture
def dependencies():
    contents = {
        "CONTEXT.md": b"# Workspace context\n",
        "references/guide.md": b"# Reference guide\n",
    }
    snapshot, blobs = make_snapshot(contents)
    reader = FakeContentReader(blobs)
    materializer = FakeFileMaterializer()

    service = WorkspaceMaterializationApplicationService(
        content_reader=reader,
        file_materializer=materializer,
    )

    return {
        "snapshot": snapshot,
        "reader": reader,
        "materializer": materializer,
        "service": service,
        "contents": contents,
    }


def test_materializes_verified_snapshot_files(dependencies, tmp_path: Path) -> None:
    destination = tmp_path / "execution-workspace"

    result = dependencies["service"].materialize(
        dependencies["snapshot"],
        destination,
    )

    assert result == destination
    assert dependencies["materializer"].destination == destination
    assert {
        entry.path: content for entry, content in dependencies["materializer"].files
    } == dependencies["contents"]


def test_reads_every_snapshot_file(dependencies) -> None:
    dependencies["service"].materialize(
        dependencies["snapshot"],
        Path("/unused"),
    )

    assert len(dependencies["reader"].read_references) == 2


def test_rejects_file_digest_mismatch(dependencies, tmp_path: Path) -> None:
    entry = dependencies["snapshot"].files[0]
    dependencies["reader"].blobs[entry.storage_ref] = b"tampered content"

    with pytest.raises(ValueError, match="digest mismatch"):
        dependencies["service"].materialize(
            dependencies["snapshot"],
            tmp_path / "workspace",
        )

    assert dependencies["materializer"].files is None


def test_rejects_file_size_mismatch(dependencies, tmp_path: Path) -> None:
    entry = dependencies["snapshot"].files[0]
    dependencies["snapshot"] = dependencies["snapshot"].model_copy(
        update={
            "files": (
                entry.model_copy(update={"size_bytes": entry.size_bytes + 1}),
                *dependencies["snapshot"].files[1:],
            )
        }
    )

    with pytest.raises(ValueError, match="size mismatch"):
        dependencies["service"].materialize(
            dependencies["snapshot"],
            tmp_path / "workspace",
        )

    assert dependencies["materializer"].files is None


def test_rejects_manifest_digest_mismatch(dependencies, tmp_path: Path) -> None:
    dependencies["snapshot"] = dependencies["snapshot"].model_copy(
        update={"content_digest": "0" * 64}
    )

    with pytest.raises(ValueError, match="manifest digest mismatch"):
        dependencies["service"].materialize(
            dependencies["snapshot"],
            tmp_path / "workspace",
        )

    assert dependencies["materializer"].files is None


def test_does_not_materialize_when_content_is_missing(
    dependencies,
    tmp_path: Path,
) -> None:
    entry = dependencies["snapshot"].files[0]
    del dependencies["reader"].blobs[entry.storage_ref]

    with pytest.raises(KeyError):
        dependencies["service"].materialize(
            dependencies["snapshot"],
            tmp_path / "workspace",
        )

    assert dependencies["materializer"].files is None


def test_supports_empty_snapshot(tmp_path: Path) -> None:
    snapshot = WorkspaceSnapshot(
        id=WorkspaceSnapshotId("snapshot-empty"),
        workspace_id=WorkspaceId("workspace-1"),
        version=1,
        content_digest=sha256(b"").hexdigest(),
        created_at=CREATED_AT,
    )
    materializer = FakeFileMaterializer()
    service = WorkspaceMaterializationApplicationService(
        content_reader=FakeContentReader({}),
        file_materializer=materializer,
    )

    result = service.materialize(snapshot, tmp_path / "empty")

    assert result == tmp_path / "empty"
    assert materializer.files == []


def test_cleanup_delegates_to_file_materializer(
    dependencies,
    tmp_path: Path,
) -> None:
    destination = tmp_path / "execution-workspace"

    dependencies["service"].cleanup(destination)

    assert dependencies["materializer"].cleanup_calls == [destination]
