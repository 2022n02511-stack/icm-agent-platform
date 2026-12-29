"""Application service for resolving authenticated external identities."""

from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

from icm_platform.domain.identities import (
    ExternalIdentity,
    Principal,
    PrincipalStatus,
)
from icm_platform.domain.primitives import PrincipalId


@dataclass(frozen=True, slots=True)
class AuthenticatedExternalIdentity:
    """External identity whose authentication has already been verified.

    Instances must originate from a trusted authentication integration.
    This value does not itself provide cryptographic proof of authentication.
    """

    issuer: str
    subject: str


class IdentityRepository(Protocol):
    """Persistence interface for platform principals and external identities."""

    def get_external_identity(
        self,
        issuer: str,
        subject: str,
    ) -> ExternalIdentity | None:
        """Retrieve an external identity by issuer and subject."""

    def get_principal(self, principal_id: PrincipalId) -> Principal | None: ...


class UnitOfWork(Protocol):
    """Transactional boundary."""

    def __call__(self) -> AbstractContextManager[None]: ...


class IdentityResolutionError(Exception):
    """Raised when an authenticated identity cannot be resolved."""


class IdentityResolutionApplicationService:
    """Resolve authenticated external identities to active platform principals."""

    def __init__(
        self,
        repository: IdentityRepository,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._repository = repository
        self._unit_of_work = unit_of_work

    def resolve(
        self,
        authenticated_identity: AuthenticatedExternalIdentity,
    ) -> Principal:
        """Resolve an authenticated external identity to an active principal."""
        with self._unit_of_work():
            external_identity = self._repository.get_external_identity(
                authenticated_identity.issuer,
                authenticated_identity.subject,
            )

            if external_identity is None:
                raise IdentityResolutionError(
                    "Authenticated identity is not registered."
                )

            principal = self._repository.get_principal(
                external_identity.principal_id,
            )

            if principal is None:
                raise IdentityResolutionError(
                    "External identity references an unknown principal."
                )

            if principal.status != PrincipalStatus.ACTIVE:
                raise IdentityResolutionError("Platform principal is disabled.")

            return principal
