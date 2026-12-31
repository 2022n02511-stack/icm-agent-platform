"""Authenticated encryption for sensitive tool invocation snapshots."""

import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from icm_platform.domain.primitives import (
    ExecutionAttemptId,
    ExecutionId,
    ToolId,
    ToolInvocationId,
)

_MAGIC = b"ICMS"
_FORMAT_VERSION = 1
_NONCE_SIZE = 12
_KEY_SIZE = 32


def build_invocation_snapshot_associated_data(
    invocation_id: ToolInvocationId,
    execution_id: ExecutionId,
    attempt_id: ExecutionAttemptId,
    tool_id: ToolId,
    operation: str,
    encryption_key_ref: str,
) -> bytes:
    """Build unambiguous authenticated data for one exact invocation."""
    fields = (
        str(invocation_id),
        str(execution_id),
        str(attempt_id),
        str(tool_id),
        operation,
        encryption_key_ref,
    )

    encoded_fields = []

    for field in fields:
        encoded = field.encode("utf-8")

        if not encoded or len(encoded) > 0xFFFFFFFF:
            raise ValueError("Invalid invocation snapshot scope field.")

        encoded_fields.append(len(encoded).to_bytes(4, "big") + encoded)

    return b"icm-tool-invocation-snapshot:v1\x00" + b"".join(encoded_fields)


class AESGCMInvocationSnapshotCipher:
    """Encrypt invocation snapshots using AES-256-GCM."""

    def encrypt(
        self,
        plaintext: bytes,
        *,
        key: bytes,
        associated_data: bytes,
    ) -> bytes:
        """Encrypt plaintext and return a versioned authenticated envelope."""
        self._validate_key(key)

        if not isinstance(plaintext, bytes):
            raise TypeError("Snapshot plaintext must be bytes.")

        if not isinstance(associated_data, bytes):
            raise TypeError("Associated data must be bytes.")

        nonce = os.urandom(_NONCE_SIZE)
        ciphertext = AESGCM(key).encrypt(nonce, plaintext, associated_data)

        return _MAGIC + bytes([_FORMAT_VERSION]) + nonce + ciphertext

    def decrypt(
        self,
        envelope: bytes,
        *,
        key: bytes,
        associated_data: bytes,
    ) -> bytes:
        """Authenticate and decrypt a versioned snapshot envelope."""
        self._validate_key(key)

        if not isinstance(associated_data, bytes):
            raise TypeError("Associated data must be bytes.")

        minimum_size = len(_MAGIC) + 1 + _NONCE_SIZE + 16

        if len(envelope) < minimum_size or not envelope.startswith(_MAGIC):
            raise ValueError("Invalid invocation snapshot envelope.")

        version = envelope[len(_MAGIC)]

        if version != _FORMAT_VERSION:
            raise ValueError("Unsupported invocation snapshot format.")

        nonce_start = len(_MAGIC) + 1
        nonce_end = nonce_start + _NONCE_SIZE
        nonce = envelope[nonce_start:nonce_end]
        ciphertext = envelope[nonce_end:]

        try:
            return AESGCM(key).decrypt(nonce, ciphertext, associated_data)
        except InvalidTag:
            raise ValueError("Invocation snapshot authentication failed.") from None

    @staticmethod
    def _validate_key(key: bytes) -> None:
        """Require an AES-256 key."""
        if not isinstance(key, bytes) or len(key) != _KEY_SIZE:
            raise ValueError("Invocation snapshot key must be 32 bytes.")
