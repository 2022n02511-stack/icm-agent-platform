"""Tests for encrypted tool invocation snapshots."""

import pytest

from icm_platform.infrastructure.storage.invocation_snapshots import (
    AESGCMInvocationSnapshotCipher,
    build_invocation_snapshot_associated_data,
)


@pytest.fixture
def cipher() -> AESGCMInvocationSnapshotCipher:
    return AESGCMInvocationSnapshotCipher()


@pytest.fixture
def key() -> bytes:
    return bytes(range(32))


def test_encrypt_and_decrypt_round_trip(
    cipher: AESGCMInvocationSnapshotCipher,
    key: bytes,
) -> None:
    plaintext = b'{"tool_id":"example","arguments":{"value":42}}'
    associated_data = b"invocation-1:execution-1:attempt-1"

    envelope = cipher.encrypt(
        plaintext,
        key=key,
        associated_data=associated_data,
    )

    assert envelope != plaintext
    assert (
        cipher.decrypt(
            envelope,
            key=key,
            associated_data=associated_data,
        )
        == plaintext
    )


def test_encryption_uses_a_fresh_nonce(
    cipher: AESGCMInvocationSnapshotCipher,
    key: bytes,
) -> None:
    plaintext = b'{"value":42}'

    first = cipher.encrypt(plaintext, key=key, associated_data=b"scope")
    second = cipher.encrypt(plaintext, key=key, associated_data=b"scope")

    assert first != second


def test_decryption_rejects_modified_ciphertext(
    cipher: AESGCMInvocationSnapshotCipher,
    key: bytes,
) -> None:
    envelope = bytearray(cipher.encrypt(b"secret", key=key, associated_data=b"scope"))
    envelope[-1] ^= 1

    with pytest.raises(ValueError, match="authentication failed"):
        cipher.decrypt(bytes(envelope), key=key, associated_data=b"scope")


def test_decryption_rejects_wrong_key(
    cipher: AESGCMInvocationSnapshotCipher,
    key: bytes,
) -> None:
    envelope = cipher.encrypt(b"secret", key=key, associated_data=b"scope")

    with pytest.raises(ValueError, match="authentication failed"):
        cipher.decrypt(
            envelope,
            key=bytes(reversed(key)),
            associated_data=b"scope",
        )


def test_decryption_rejects_different_associated_data(
    cipher: AESGCMInvocationSnapshotCipher,
    key: bytes,
) -> None:
    envelope = cipher.encrypt(b"secret", key=key, associated_data=b"scope-1")

    with pytest.raises(ValueError, match="authentication failed"):
        cipher.decrypt(envelope, key=key, associated_data=b"scope-2")


@pytest.mark.parametrize(
    "envelope",
    [
        b"",
        b"invalid",
        b"ICMS",
        b"ICMS\x01",
        b"ICMS\x01" + bytes(12),
    ],
)
def test_decryption_rejects_invalid_envelopes(
    cipher: AESGCMInvocationSnapshotCipher,
    key: bytes,
    envelope: bytes,
) -> None:
    with pytest.raises(ValueError):
        cipher.decrypt(envelope, key=key, associated_data=b"scope")


def test_encryption_rejects_invalid_key(
    cipher: AESGCMInvocationSnapshotCipher,
) -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        cipher.encrypt(b"secret", key=b"short", associated_data=b"scope")


def test_decryption_rejects_invalid_key(
    cipher: AESGCMInvocationSnapshotCipher,
) -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        cipher.decrypt(b"invalid", key=b"short", associated_data=b"scope")


def test_associated_data_is_deterministic() -> None:
    first = build_invocation_snapshot_associated_data(
        "invocation-1",
        "execution-1",
        "attempt-1",
        "tool-1",
        "read",
        "env://ICM_SNAPSHOT_KEY",
    )
    second = build_invocation_snapshot_associated_data(
        "invocation-1",
        "execution-1",
        "attempt-1",
        "tool-1",
        "read",
        "env://ICM_SNAPSHOT_KEY",
    )

    assert first == second


@pytest.mark.parametrize(
    (
        "invocation_id",
        "execution_id",
        "attempt_id",
        "tool_id",
        "operation",
        "key_ref",
    ),
    [
        (
            "invocation-2",
            "execution-1",
            "attempt-1",
            "tool-1",
            "read",
            "env://ICM_SNAPSHOT_KEY",
        ),
        (
            "invocation-1",
            "execution-2",
            "attempt-1",
            "tool-1",
            "read",
            "env://ICM_SNAPSHOT_KEY",
        ),
        (
            "invocation-1",
            "execution-1",
            "attempt-2",
            "tool-1",
            "read",
            "env://ICM_SNAPSHOT_KEY",
        ),
        (
            "invocation-1",
            "execution-1",
            "attempt-1",
            "tool-2",
            "read",
            "env://ICM_SNAPSHOT_KEY",
        ),
        (
            "invocation-1",
            "execution-1",
            "attempt-1",
            "tool-1",
            "write",
            "env://ICM_SNAPSHOT_KEY",
        ),
        (
            "invocation-1",
            "execution-1",
            "attempt-1",
            "tool-1",
            "read",
            "env://OTHER_KEY",
        ),
    ],
)
def test_associated_data_binds_every_scope_field(
    invocation_id: str,
    execution_id: str,
    attempt_id: str,
    tool_id: str,
    operation: str,
    key_ref: str,
) -> None:
    original = build_invocation_snapshot_associated_data(
        "invocation-1",
        "execution-1",
        "attempt-1",
        "tool-1",
        "read",
        "env://ICM_SNAPSHOT_KEY",
    )
    changed = build_invocation_snapshot_associated_data(
        invocation_id,
        execution_id,
        attempt_id,
        tool_id,
        operation,
        key_ref,
    )

    assert changed != original


def test_associated_data_handles_delimiter_containing_identifiers() -> None:
    first = build_invocation_snapshot_associated_data(
        "invocation:a",
        "execution",
        "attempt",
        "tool",
        "read",
        "env://ICM_SNAPSHOT_KEY",
    )
    second = build_invocation_snapshot_associated_data(
        "invocation",
        "a:execution",
        "attempt",
        "tool",
        "read",
        "env://ICM_SNAPSHOT_KEY",
    )

    assert first != second


def test_encrypted_snapshot_cannot_be_decrypted_under_another_scope() -> None:
    cipher = AESGCMInvocationSnapshotCipher()
    key = bytes(range(32))

    original_scope = build_invocation_snapshot_associated_data(
        "invocation-1",
        "execution-1",
        "attempt-1",
        "tool-1",
        "read",
        "env://ICM_SNAPSHOT_KEY",
    )
    different_scope = build_invocation_snapshot_associated_data(
        "invocation-1",
        "execution-1",
        "attempt-2",
        "tool-1",
        "read",
        "env://ICM_SNAPSHOT_KEY",
    )

    envelope = cipher.encrypt(
        b'{"arguments":{"id":42}}',
        key=key,
        associated_data=original_scope,
    )

    with pytest.raises(ValueError, match="authentication failed"):
        cipher.decrypt(
            envelope,
            key=key,
            associated_data=different_scope,
        )
