"""Tests for workspace snapshot capture application service."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest

from icm_platform.application.workspace_snapshot_capture import (
    WorkspaceSnapshotCaptureApplicationService,
)
from icm_platform.domain.primitives import (
    WorkspaceId,
    WorkspaceSnapshotId,
)
from icm_platform.domain.workspaces import (
    Workspace,
    WorkspaceSnapshot,
    WorkspaceStatus,
)
from icm_platform.infrastructure.workspaces.discovery import WorkspaceDiscovery

CREATED_AT = datetime(2026, 12, 26, tzinfo=UTC)
WORKSPACE_ID = WorkspaceId("workspace-1")


def digest(content: bytes) -> str:
    return sha256(content).hexdigest()


class FakeDiscovery:
    def __init__(self, files: tuple[Path, ...]) -> None:
        self.files = files

    def discover(self, root: Path) -> WorkspaceDiscovery:
        return WorkspaceDiscovery(
            root=root.resolve(),
            entrypoint=None,
            context=None,
            stage_contexts=(),
            reference_files=(),
            artifact_files=(),
            files=self.files,
            manifest=None,
        )


class FakeFileReader:
    def __init__(self, contents: dict[Path, bytes]) -> None:
        self.contents = contents
        self.read_paths: list[Path] = []
        self.fail_on: Path | None = None

    def read_bytes(self, path: Path) -> bytes:
        self.read_paths.append(path)
        if path == self.fail_on:
            raise OSError("Unable to read workspace file.")
        return self.contents[path]


class FakeContentStorage:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}
        self.fail_on: bytes | None = None

    def store(self, content: bytes) -> str:
        if content == self.fail_on:
            raise OSError("Unable to store workspace content.")

        content_digest = digest(content)
        self.blobs.setdefault(content_digest, content)
        return f"sha256:{content_digest}"


class FakeWorkspaceRepository:
    def __init__(self, workspace: Workspace | None) -> None:
        self.workspace = workspace
        self.snapshots: dict[WorkspaceSnapshotId, WorkspaceSnapshot] = {}
        self.saved: list[WorkspaceSnapshot] = []
        self.fail_on_save = False

    def get_workspace(self, workspace_id: WorkspaceId) -> Workspace | None:
        if self.workspace is not None and self.workspace.id == workspace_id:
            return self.workspace
        return None

    def list_snapshots(
        self,
        workspace_id: WorkspaceId,
    ) -> tuple[WorkspaceSnapshot, ...]:
        return tuple(
            sorted(
                (
                    snapshot
                    for snapshot in self.snapshots.values()
                    if snapshot.workspace_id == workspace_id
                ),
                key=lambda snapshot: snapshot.version,
            )
        )

    def save_snapshot(self, snapshot: WorkspaceSnapshot) -> None:
        if self.fail_on_save:
            raise RuntimeError("Snapshot persistence failed.")
        if snapshot.id in self.snapshots:
            raise ValueError("Snapshot already exists.")
        self.snapshots[snapshot.id] = snapshot
        self.saved.append(snapshot)


class FakeUnitOfWork:
    def __init__(self, repository: FakeWorkspaceRepository) -> None:
        self.repository = repository
        self.commits = 0
        self.rollbacks = 0

    @contextmanager
    def __call__(self) -> Iterator[None]:
        snapshots = self.repository.snapshots.copy()
        saved = self.repository.saved.copy()

        try:
            yield
        except Exception:
            self.repository.snapshots = snapshots
            self.repository.saved = saved
            self.rollbacks += 1
            raise
        else:
            self.commits += 1


class FakeIdFactory:
    def __init__(self) -> None:
        self.counter = 0

    def __call__(self) -> WorkspaceSnapshotId:
        self.counter += 1
        return WorkspaceSnapshotId(f"snapshot-{self.counter}")


class FakeClock:
    def __call__(self) -> datetime:
        return CREATED_AT


@pytest.fixture
def workspace_root(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    root.mkdir()
    return root


@pytest.fixture
def capture_dependencies(workspace_root: Path):
    files = (
        workspace_root / "CONTEXT.md",
        workspace_root / "references" / "guide.md",
    )
    contents = {
        files[0]: b"# Workspace context\n",
        files[1]: b"# Reference guide\n",
    }

    repository = FakeWorkspaceRepository(
        Workspace(id=WORKSPACE_ID, created_at=CREATED_AT)
    )
    discovery = FakeDiscovery(files)
    reader = FakeFileReader(contents)
    storage = FakeContentStorage()
    unit_of_work = FakeUnitOfWork(repository)
    id_factory = FakeIdFactory()
    clock = FakeClock()

    return {
        "repository": repository,
        "discovery": discovery,
        "reader": reader,
        "storage": storage,
        "unit_of_work": unit_of_work,
        "id_factory": id_factory,
        "clock": clock,
        "contents": contents,
        "files": files,
    }


@pytest.fixture
def service(capture_dependencies):
    from icm_platform.application.workspace_snapshot_capture import (
        WorkspaceSnapshotCaptureApplicationService,
    )

    dependencies = capture_dependencies
    return WorkspaceSnapshotCaptureApplicationService(
        repository=dependencies["repository"],
        discovery_reader=dependencies["discovery"],
        file_reader=dependencies["reader"],
        content_storage=dependencies["storage"],
        unit_of_work=dependencies["unit_of_work"],
        id_factory=dependencies["id_factory"],
        clock=dependencies["clock"],
    )


def test_captures_all_discovered_files(service, capture_dependencies, workspace_root):
    snapshot = service.capture(WORKSPACE_ID, workspace_root)

    assert len(snapshot.files) == 2
    assert {file.path for file in snapshot.files} == {
        "CONTEXT.md",
        "references/guide.md",
    }
    assert len(capture_dependencies["repository"].saved) == 1


def test_calculates_file_digests_and_sizes(
    service,
    capture_dependencies,
    workspace_root,
):
    snapshot = service.capture(WORKSPACE_ID, workspace_root)

    manifest = {file.path: file for file in snapshot.files}

    for path, content in capture_dependencies["contents"].items():
        relative = path.relative_to(workspace_root).as_posix()
        entry = manifest[relative]

        assert entry.content_digest == digest(content)
        assert entry.size_bytes == len(content)
        assert entry.storage_ref == f"sha256:{digest(content)}"


def test_calculates_deterministic_snapshot_digest(
    service,
    capture_dependencies,
    workspace_root,
):
    first = service.capture(WORKSPACE_ID, workspace_root)

    capture_dependencies["discovery"].files = tuple(
        reversed(capture_dependencies["files"])
    )
    second = service.capture(WORKSPACE_ID, workspace_root)

    assert first.content_digest == second.content_digest


def test_creates_first_snapshot_with_version_one(
    service,
    workspace_root,
):
    snapshot = service.capture(WORKSPACE_ID, workspace_root)

    assert snapshot.version == 1


def test_increments_snapshot_version(
    service,
    capture_dependencies,
    workspace_root,
):
    first = service.capture(WORKSPACE_ID, workspace_root)
    second = service.capture(WORKSPACE_ID, workspace_root)

    assert first.version == 1
    assert second.version == 2


def test_captures_empty_workspace(
    service,
    capture_dependencies,
    workspace_root,
):
    capture_dependencies["discovery"].files = ()

    snapshot = service.capture(WORKSPACE_ID, workspace_root)

    assert snapshot.files == ()
    assert snapshot.version == 1
    assert snapshot.content_digest == digest(b"")


def test_rejects_unknown_workspace(
    service,
    capture_dependencies,
    workspace_root,
):
    with pytest.raises(ValueError, match="Workspace not found"):
        service.capture(WorkspaceId("missing"), workspace_root)

    assert capture_dependencies["repository"].saved == []


def test_rejects_archived_workspace(
    capture_dependencies,
    workspace_root,
):
    from icm_platform.application.workspace_snapshot_capture import (
        WorkspaceSnapshotCaptureApplicationService,
    )

    dependencies = capture_dependencies
    dependencies["repository"].workspace = dependencies[
        "repository"
    ].workspace.model_copy(update={"status": WorkspaceStatus.ARCHIVED})

    service = WorkspaceSnapshotCaptureApplicationService(
        repository=dependencies["repository"],
        discovery_reader=dependencies["discovery"],
        file_reader=dependencies["reader"],
        content_storage=dependencies["storage"],
        unit_of_work=dependencies["unit_of_work"],
        id_factory=dependencies["id_factory"],
        clock=dependencies["clock"],
    )

    with pytest.raises(ValueError, match="archived"):
        service.capture(WORKSPACE_ID, workspace_root)

    assert dependencies["repository"].saved == []


def test_rolls_back_metadata_when_persistence_fails(
    service,
    capture_dependencies,
    workspace_root,
):
    capture_dependencies["repository"].fail_on_save = True

    with pytest.raises(RuntimeError, match="persistence failed"):
        service.capture(WORKSPACE_ID, workspace_root)

    assert capture_dependencies["repository"].snapshots == {}
    assert capture_dependencies["unit_of_work"].rollbacks == 1


def test_does_not_persist_snapshot_when_file_read_fails(
    service,
    capture_dependencies,
    workspace_root,
):
    failing_path = capture_dependencies["files"][0]
    capture_dependencies["reader"].fail_on = failing_path

    with pytest.raises(OSError, match="Unable to read"):
        service.capture(WORKSPACE_ID, workspace_root)

    assert capture_dependencies["repository"].saved == []


def test_rejects_discovered_file_outside_workspace_root(
    service,
    capture_dependencies,
    workspace_root,
    tmp_path,
):
    outside = tmp_path / "outside.md"
    outside.write_bytes(b"outside")

    capture_dependencies["discovery"].files = (outside,)

    with pytest.raises(ValueError, match="outside workspace"):
        service.capture(WORKSPACE_ID, workspace_root)

    assert capture_dependencies["repository"].saved == []


def test_rejects_symlinked_files(
    service,
    capture_dependencies,
    workspace_root,
    tmp_path,
):
    target = tmp_path / "target.md"
    target.write_bytes(b"target")

    link = workspace_root / "linked.md"
    link.symlink_to(target)

    capture_dependencies["discovery"].files = (link,)

    with pytest.raises(ValueError, match="symlink"):
        service.capture(WORKSPACE_ID, workspace_root)

    assert capture_dependencies["repository"].saved == []


def test_preserves_created_by(
    service,
    workspace_root,
):
    from icm_platform.domain.primitives import AgentId

    agent_id = AgentId("agent-1")

    snapshot = service.capture(
        WORKSPACE_ID,
        workspace_root,
        created_by=agent_id,
    )

    assert snapshot.created_by == agent_id


def test_does_not_persist_snapshot_when_content_storage_fails(
    service: WorkspaceSnapshotCaptureApplicationService,
    capture_dependencies: dict[str, object],
    workspace_root: Path,
) -> None:
    dependencies = capture_dependencies
    repository = dependencies["repository"]
    storage = dependencies["storage"]
    files = dependencies["files"]
    contents = dependencies["contents"]

    storage.fail_on = contents[files[0]]

    with pytest.raises(OSError):
        service.capture(WORKSPACE_ID, workspace_root)

    assert repository.saved == []
    assert repository.snapshots == {}


class TrackingUnitOfWork:
    """Tracks whether the delegated database transaction is active."""

    def __init__(self, delegate: FakeUnitOfWork) -> None:
        self._delegate = delegate
        self.active = False

    @contextmanager
    def __call__(self):
        with self._delegate():
            self.active = True
            try:
                yield
            finally:
                self.active = False


def test_reads_and_stores_content_outside_database_transaction(
    service: WorkspaceSnapshotCaptureApplicationService,
    capture_dependencies: dict[str, object],
    workspace_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dependencies = capture_dependencies
    reader = dependencies["reader"]
    storage = dependencies["storage"]

    tracking_uow = TrackingUnitOfWork(dependencies["unit_of_work"])
    service._unit_of_work = tracking_uow

    original_read = reader.read_bytes
    original_store = storage.store

    def tracked_read(path: Path) -> bytes:
        assert not tracking_uow.active
        return original_read(path)

    def tracked_store(content: bytes) -> str:
        assert not tracking_uow.active
        return original_store(content)

    monkeypatch.setattr(reader, "read_bytes", tracked_read)
    monkeypatch.setattr(storage, "store", tracked_store)

    snapshot = service.capture(WORKSPACE_ID, workspace_root)

    assert len(snapshot.files) == 2
    assert not tracking_uow.active


def test_rejects_unknown_workspace_before_reading_or_storing_content(
    service: WorkspaceSnapshotCaptureApplicationService,
    capture_dependencies: dict[str, object],
    workspace_root: Path,
) -> None:
    dependencies = capture_dependencies
    reader = dependencies["reader"]
    storage = dependencies["storage"]

    with pytest.raises(ValueError, match="Workspace not found"):
        service.capture(WorkspaceId("missing"), workspace_root)

    assert reader.read_paths == []
    assert storage.blobs == {}
    assert dependencies["repository"].saved == []


def test_rejects_archived_workspace_before_reading_or_storing_content(
    capture_dependencies: dict[str, object],
    workspace_root: Path,
) -> None:
    dependencies = capture_dependencies
    repository = dependencies["repository"]
    repository.workspace = repository.workspace.model_copy(
        update={"status": WorkspaceStatus.ARCHIVED}
    )

    service = WorkspaceSnapshotCaptureApplicationService(
        repository=repository,
        discovery_reader=dependencies["discovery"],
        file_reader=dependencies["reader"],
        content_storage=dependencies["storage"],
        unit_of_work=dependencies["unit_of_work"],
        id_factory=dependencies["id_factory"],
        clock=dependencies["clock"],
    )

    with pytest.raises(ValueError, match="archived"):
        service.capture(WORKSPACE_ID, workspace_root)

    assert dependencies["reader"].read_paths == []
    assert dependencies["storage"].blobs == {}
    assert repository.saved == []


def test_rechecks_workspace_status_before_persisting_snapshot(
    service: WorkspaceSnapshotCaptureApplicationService,
    capture_dependencies: dict[str, object],
    workspace_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = capture_dependencies["repository"]
    active_workspace = repository.workspace
    archived_workspace = active_workspace.model_copy(
        update={"status": WorkspaceStatus.ARCHIVED}
    )
    calls = 0

    def get_workspace(workspace_id: WorkspaceId) -> Workspace | None:
        nonlocal calls
        calls += 1
        return active_workspace if calls == 1 else archived_workspace

    monkeypatch.setattr(repository, "get_workspace", get_workspace)

    with pytest.raises(ValueError, match="archived"):
        service.capture(WORKSPACE_ID, workspace_root)

    assert calls == 2
    assert repository.saved == []
    assert repository.snapshots == {}
