"""Key resolution for encrypted invocation snapshots."""

import base64
import binascii

from icm_platform.infrastructure.credentials import CredentialResolver


class CredentialInvocationSnapshotKeyResolver:
    """Resolve Base64-encoded AES-256 keys through credential infrastructure."""

    def __init__(self, credentials: CredentialResolver) -> None:
        self._credentials = credentials

    def resolve(self, key_ref: str) -> bytes:
        """Resolve and validate a 32-byte AES-256 key."""
        secret = self._credentials.resolve(key_ref)

        try:
            key = base64.b64decode(secret, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError(
                "Invocation snapshot encryption key must be valid Base64."
            ) from None

        if len(key) != 32:
            raise ValueError(
                "Invocation snapshot encryption key must decode to 32 bytes."
            )

        return key
