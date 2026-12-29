"""Application contracts for authenticating external identities."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class AuthenticationRequest:
    """Credentials and login-transaction context for authentication."""

    id_token: str
    expected_nonce: str


@dataclass(frozen=True, slots=True)
class AuthenticatedExternalIdentity:
    """External identity whose authentication has already been verified.

    Instances must originate from a trusted authentication integration.
    This value does not itself provide cryptographic proof of authentication.
    """

    issuer: str
    subject: str


class AuthenticationError(Exception):
    """Raised when an authentication credential cannot be verified."""


class AuthenticationProvider(Protocol):
    """Verify credentials issued by a trusted external identity provider."""

    def authenticate(
        self,
        request: AuthenticationRequest,
    ) -> AuthenticatedExternalIdentity:
        """Validate an OIDC ID token against its login transaction."""
        ...
