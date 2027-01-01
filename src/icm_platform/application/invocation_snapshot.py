"""Application service for encrypted tool invocation snapshots."""

import json
from datetime import datetime
from typing import Protocol

from icm_platform.domain.primitives import (
    ExecutionAttemptId,
    ExecutionId,
    ToolId,
    ToolInvocationId,
    thaw_json,
)
from icm_platform.domain.tools import ToolInvocation, ToolInvocationSnapshot

SNAPSHOT_FORMAT_VERSION = 1


class ContentStorage(Protocol):
    """Storage interface for encrypted snapshot content."""

    def store(self, content: bytes) -> str: ...

    def read(self, storage_ref: str) -> bytes: ...


class InvocationSnapshotCipher(Protocol):
    """Authenticated encryption interface for invocation snapshots."""

    def encrypt(
        self,
        plaintext: bytes,
        *,
        key: bytes,
        associated_data: bytes,
    ) -> bytes: ...

    def decrypt(
        self,
        envelope: bytes,
        *,
        key: bytes,
        associated_data: bytes,
    ) -> bytes: ...


class InvocationSnapshotKeyResolver(Protocol):
    """Resolve an opaque encryption-key reference."""

    def resolve(self, key_ref: str) -> bytes: ...


class AssociatedDataBuilder(Protocol):
    """Build authenticated data for a snapshot's execution scope."""

    def __call__(
        self,
        invocation_id: ToolInvocationId,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
        tool_id: ToolId,
        operation: str,
        encryption_key_ref: str,
    ) -> bytes: ...


class ToolInvocationSnapshotRepository(Protocol):
    """Retrieve persisted invocation snapshot metadata."""

    def get(
        self,
        invocation_id: ToolInvocationId,
    ) -> ToolInvocationSnapshot | None: ...


class InvocationSnapshotApplicationService:
    """Encrypt, store, retrieve, and reconstruct tool invocations."""

    def __init__(
        self,
        content_storage: ContentStorage,
        cipher: InvocationSnapshotCipher,
        key_resolver: InvocationSnapshotKeyResolver,
        associated_data_builder: AssociatedDataBuilder,
        snapshot_repository: ToolInvocationSnapshotRepository,
        encryption_key_ref: str,
    ) -> None:
        if not encryption_key_ref:
            raise ValueError("An invocation snapshot encryption key is required.")

        self._content_storage = content_storage
        self._cipher = cipher
        self._key_resolver = key_resolver
        self._associated_data_builder = associated_data_builder
        self._snapshot_repository = snapshot_repository
        self._encryption_key_ref = encryption_key_ref

    def create(
        self,
        invocation: ToolInvocation,
        invocation_id: ToolInvocationId,
        attempt_id: ExecutionAttemptId,
        created_at: datetime,
    ) -> ToolInvocationSnapshot:
        """Encrypt and store an invocation, returning its metadata."""

        payload = {
            "format_version": SNAPSHOT_FORMAT_VERSION,
            "invocation_id": str(invocation_id),
            "execution_id": str(invocation.execution_id),
            "attempt_id": str(attempt_id),
            "tool_id": str(invocation.tool_id),
            "operation": invocation.operation,
            "arguments": thaw_json(invocation.arguments),
        }

        plaintext = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")

        key = self._key_resolver.resolve(self._encryption_key_ref)
        associated_data = self._associated_data_builder(
            invocation_id,
            invocation.execution_id,
            attempt_id,
            invocation.tool_id,
            invocation.operation,
            self._encryption_key_ref,
        )

        envelope = self._cipher.encrypt(
            plaintext,
            key=key,
            associated_data=associated_data,
        )
        storage_ref = self._content_storage.store(envelope)

        return ToolInvocationSnapshot(
            invocation_id=invocation_id,
            execution_id=invocation.execution_id,
            attempt_id=attempt_id,
            storage_ref=storage_ref,
            encryption_key_ref=self._encryption_key_ref,
            format_version=SNAPSHOT_FORMAT_VERSION,
            created_at=created_at,
        )

    def load(
        self,
        invocation_id: ToolInvocationId,
        expected_execution_id: ExecutionId,
        expected_attempt_id: ExecutionAttemptId,
        expected_tool_id: ToolId,
        expected_operation: str,
    ) -> ToolInvocation:
        """Authenticate, decrypt, and reconstruct a stored invocation."""

        snapshot = self._snapshot_repository.get(invocation_id)
        if snapshot is None:
            raise ValueError("Invocation snapshot was not found.")

        if snapshot.invocation_id != invocation_id:
            raise ValueError("Invocation snapshot identity mismatch.")

        if (
            snapshot.execution_id != expected_execution_id
            or snapshot.attempt_id != expected_attempt_id
        ):
            raise ValueError("Invocation snapshot scope does not match.")

        if snapshot.format_version != SNAPSHOT_FORMAT_VERSION:
            raise ValueError("Unsupported invocation snapshot format.")

        key = self._key_resolver.resolve(snapshot.encryption_key_ref)
        associated_data = self._associated_data_builder(
            snapshot.invocation_id,
            snapshot.execution_id,
            snapshot.attempt_id,
            expected_tool_id,
            expected_operation,
            snapshot.encryption_key_ref,
        )

        envelope = self._content_storage.read(snapshot.storage_ref)
        plaintext = self._cipher.decrypt(
            envelope,
            key=key,
            associated_data=associated_data,
        )

        try:
            payload = json.loads(
                plaintext.decode("utf-8"),
                object_pairs_hook=self._reject_duplicate_keys,
                parse_constant=self._reject_json_constant,
            )
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            raise ValueError("Invocation snapshot payload is invalid.") from None

        if not isinstance(payload, dict):
            raise ValueError("Invocation snapshot payload must be an object.")

        expected_fields = {
            "format_version",
            "invocation_id",
            "execution_id",
            "attempt_id",
            "tool_id",
            "operation",
            "arguments",
        }
        if set(payload) != expected_fields:
            raise ValueError("Invocation snapshot payload has an invalid structure.")

        if payload["format_version"] != SNAPSHOT_FORMAT_VERSION:
            raise ValueError("Unsupported invocation snapshot payload format.")

        if (
            payload["invocation_id"] != str(snapshot.invocation_id)
            or payload["execution_id"] != str(snapshot.execution_id)
            or payload["attempt_id"] != str(snapshot.attempt_id)
            or payload["tool_id"] != str(expected_tool_id)
            or payload["operation"] != expected_operation
        ):
            raise ValueError("Invocation snapshot scope does not match.")

        try:
            return ToolInvocation.model_validate(
                {
                    "execution_id": payload["execution_id"],
                    "tool_id": payload["tool_id"],
                    "operation": payload["operation"],
                    "arguments": payload["arguments"],
                }
            )
        except (TypeError, ValueError):
            raise ValueError("Invocation snapshot invocation is invalid.") from None

    @staticmethod
    def _reject_duplicate_keys(
        pairs: list[tuple[str, object]],
    ) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON object key.")
            result[key] = value
        return result

    @staticmethod
    def _reject_json_constant(value: str) -> None:
        raise ValueError(f"Invalid JSON constant: {value}")
