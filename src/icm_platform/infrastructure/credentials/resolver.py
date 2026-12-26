"""Credential resolution interfaces for infrastructure integrations."""

from typing import Protocol


class CredentialResolver(Protocol):
    """Resolve opaque credential references into secret values."""

    def resolve(self, credential_ref: str) -> str:
        """Return the secret associated with a credential reference."""
        ...
