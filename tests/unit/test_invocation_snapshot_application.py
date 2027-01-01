"""Tests for the invocation snapshot application service."""

from datetime import UTC, datetime

import pytest

from icm_platform.application.invocation_snapshot import (
    InvocationSnapshotApplicationService,
)
from icm_platform.domain.tools import ToolInvocation, ToolInvocationSnapshot
from icm_platform.infrastructure.storage.invocation_snapshots import (
    AESGCMInvocationSnapshotCipher,
    build_invocation_snapshot_associated_data,
)

CREATED_AT = datetime(2027, 1, 1, tzinfo=UTC)
KEY_REF = "env://ICM_SNAPSHOT_KEY"
KEY = bytes(range(32))


class FakeContentStorage:
    def __init__(self) -> None:
        self.content: dict[str, bytes] = {}

    def store(self, content: bytes) -> str:
        storage_ref = f"snapshot-{len(self.content) + 1}"
        self.content[storage_ref] = content
        return storage_ref

    def read(self, storage_ref: str) -> bytes:
        return self.content[storage_ref]


class FakeKeyResolver:
    def resolve(self, key_ref: str) -> bytes:
        assert key_ref == KEY_REF
        return KEY


class FakeSnapshotRepository:
    def __init__(self) -> None:
        self.snapshots: dict[str, ToolInvocationSnapshot] = {}

    def get(self, invocation_id: str) -> ToolInvocationSnapshot | None:
        return self.snapshots.get(invocation_id)


@pytest.fixture
def storage() -> FakeContentStorage:
    return FakeContentStorage()


@pytest.fixture
def repository() -> FakeSnapshotRepository:
    return FakeSnapshotRepository()


@pytest.fixture
def service(
    storage: FakeContentStorage,
    repository: FakeSnapshotRepository,
) -> InvocationSnapshotApplicationService:
    return InvocationSnapshotApplicationService(
        content_storage=storage,
        cipher=AESGCMInvocationSnapshotCipher(),
        key_resolver=FakeKeyResolver(),
        associated_data_builder=build_invocation_snapshot_associated_data,
        snapshot_repository=repository,
        encryption_key_ref=KEY_REF,
    )


@pytest.fixture
def invocation() -> ToolInvocation:
    return ToolInvocation(
        execution_id="execution-1",
        tool_id="filesystem",
        operation="read",
        arguments={
            "path": "report.txt",
            "options": {"encoding": "utf-8"},
            "secret": "sensitive-value",
        },
    )


def test_create_encrypts_and_stores_invocation(
    service: InvocationSnapshotApplicationService,
    storage: FakeContentStorage,
    invocation: ToolInvocation,
) -> None:
    snapshot = service.create(
        invocation=invocation,
        invocation_id="invocation-1",
        attempt_id="attempt-1",
        created_at=CREATED_AT,
    )

    assert snapshot.invocation_id == "invocation-1"
    assert snapshot.execution_id == invocation.execution_id
    assert snapshot.attempt_id == "attempt-1"
    assert snapshot.encryption_key_ref == KEY_REF
    assert snapshot.format_version == 1
    assert snapshot.created_at == CREATED_AT

    encrypted = storage.read(snapshot.storage_ref)
    assert encrypted
    assert b"sensitive-value" not in encrypted
    assert b"report.txt" not in encrypted


def test_load_reconstructs_exact_invocation(
    service: InvocationSnapshotApplicationService,
    storage: FakeContentStorage,
    repository: FakeSnapshotRepository,
    invocation: ToolInvocation,
) -> None:
    snapshot = service.create(
        invocation=invocation,
        invocation_id="invocation-1",
        attempt_id="attempt-1",
        created_at=CREATED_AT,
    )
    repository.snapshots["invocation-1"] = snapshot

    restored = service.load(
        invocation_id="invocation-1",
        expected_tool_id="filesystem",
        expected_operation="read",
        expected_execution_id="execution-1",
        expected_attempt_id="attempt-1",
    )

    assert restored == invocation


def test_load_rejects_unknown_snapshot(
    service: InvocationSnapshotApplicationService,
) -> None:
    with pytest.raises(ValueError, match="not found"):
        service.load(
            invocation_id="invocation-1",
            expected_tool_id="filesystem",
            expected_operation="read",
            expected_execution_id="execution-1",
            expected_attempt_id="attempt-1",
        )


def test_load_rejects_unsupported_format(
    service: InvocationSnapshotApplicationService,
    repository: FakeSnapshotRepository,
    invocation: ToolInvocation,
) -> None:
    snapshot = service.create(
        invocation=invocation,
        invocation_id="invocation-1",
        attempt_id="attempt-1",
        created_at=CREATED_AT,
    )
    repository.snapshots["invocation-1"] = snapshot.model_copy(
        update={"format_version": 2}
    )

    with pytest.raises(ValueError, match="Unsupported"):
        service.load(
            invocation_id="invocation-1",
            expected_tool_id="filesystem",
            expected_operation="read",
            expected_execution_id="execution-1",
            expected_attempt_id="attempt-1",
        )


@pytest.mark.parametrize(
    ("tool_id", "operation"),
    [
        ("other-tool", "read"),
        ("filesystem", "write"),
    ],
)
def test_load_rejects_wrong_authenticated_scope(
    service: InvocationSnapshotApplicationService,
    repository: FakeSnapshotRepository,
    invocation: ToolInvocation,
    tool_id: str,
    operation: str,
) -> None:
    snapshot = service.create(
        invocation=invocation,
        invocation_id="invocation-1",
        attempt_id="attempt-1",
        created_at=CREATED_AT,
    )
    repository.snapshots["invocation-1"] = snapshot

    with pytest.raises(ValueError, match="authentication failed"):
        service.load(
            invocation_id="invocation-1",
            expected_tool_id=tool_id,
            expected_operation=operation,
            expected_execution_id="execution-1",
            expected_attempt_id="attempt-1",
        )


def test_load_rejects_modified_ciphertext(
    service: InvocationSnapshotApplicationService,
    storage: FakeContentStorage,
    repository: FakeSnapshotRepository,
    invocation: ToolInvocation,
) -> None:
    snapshot = service.create(
        invocation=invocation,
        invocation_id="invocation-1",
        attempt_id="attempt-1",
        created_at=CREATED_AT,
    )
    repository.snapshots["invocation-1"] = snapshot

    envelope = bytearray(storage.read(snapshot.storage_ref))
    envelope[-1] ^= 1
    storage.content[snapshot.storage_ref] = bytes(envelope)

    with pytest.raises(ValueError, match="authentication failed"):
        service.load(
            invocation_id="invocation-1",
            expected_tool_id="filesystem",
            expected_operation="read",
            expected_execution_id="execution-1",
            expected_attempt_id="attempt-1",
        )


def test_load_rejects_wrong_execution_or_attempt(
    service: InvocationSnapshotApplicationService,
    repository: FakeSnapshotRepository,
    invocation: ToolInvocation,
) -> None:
    snapshot = service.create(
        invocation=invocation,
        invocation_id="invocation-1",
        attempt_id="attempt-1",
        created_at=CREATED_AT,
    )
    repository.snapshots["invocation-1"] = snapshot

    with pytest.raises(ValueError, match="scope does not match"):
        service.load(
            invocation_id="invocation-1",
            expected_execution_id="execution-2",
            expected_attempt_id="attempt-1",
            expected_tool_id="filesystem",
            expected_operation="read",
        )

    with pytest.raises(ValueError, match="scope does not match"):
        service.load(
            invocation_id="invocation-1",
            expected_execution_id="execution-1",
            expected_attempt_id="attempt-2",
            expected_tool_id="filesystem",
            expected_operation="read",
        )
