"""Tests for invocation snapshot encryption key resolution."""

import base64

import pytest

from icm_platform.infrastructure.storage import (
    CredentialInvocationSnapshotKeyResolver,
)


class FakeCredentialResolver:
    """Return a configured secret for key-resolution tests."""

    def __init__(self, secret: str) -> None:
        self.secret = secret

    def resolve(self, credential_ref: str) -> str:
        return self.secret


def test_resolves_valid_aes256_key() -> None:
    key = bytes(range(32))
    credentials = FakeCredentialResolver(base64.b64encode(key).decode())
    resolver = CredentialInvocationSnapshotKeyResolver(credentials)

    assert resolver.resolve("env://ICM_SNAPSHOT_KEY") == key


@pytest.mark.parametrize("secret", ["not-base64!", "%%%"])
def test_rejects_invalid_base64(secret: str) -> None:
    resolver = CredentialInvocationSnapshotKeyResolver(FakeCredentialResolver(secret))

    with pytest.raises(ValueError, match="valid Base64"):
        resolver.resolve("env://ICM_SNAPSHOT_KEY")


@pytest.mark.parametrize("key", [b"", b"short", bytes(range(16)), bytes(range(31))])
def test_rejects_keys_that_are_not_32_bytes(key: bytes) -> None:
    secret = base64.b64encode(key).decode()
    resolver = CredentialInvocationSnapshotKeyResolver(FakeCredentialResolver(secret))

    with pytest.raises(ValueError, match="32 bytes"):
        resolver.resolve("env://ICM_SNAPSHOT_KEY")


def test_does_not_expose_invalid_secret() -> None:
    secret = "private-invalid-key-material"
    resolver = CredentialInvocationSnapshotKeyResolver(FakeCredentialResolver(secret))

    with pytest.raises(ValueError) as error:
        resolver.resolve("env://ICM_SNAPSHOT_KEY")

    assert secret not in str(error.value)
