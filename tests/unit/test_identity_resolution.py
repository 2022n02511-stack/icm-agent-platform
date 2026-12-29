from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest

from icm_platform.application.authentication import (
    AuthenticatedExternalIdentity,
    AuthenticationError,
    AuthenticationProvider,
    AuthenticationRequest,
)
from icm_platform.application.identity_resolution import (
    IdentityResolutionApplicationService,
    IdentityResolutionError,
)
from icm_platform.domain.identities import (
    ExternalIdentity,
    Principal,
    PrincipalStatus,
    PrincipalType,
)
from icm_platform.domain.primitives import PrincipalId

CREATED_AT = datetime(2026, 12, 29, tzinfo=UTC)


class FakeIdentityRepository:
    def __init__(
        self,
        external_identity: ExternalIdentity | None = None,
        principal: Principal | None = None,
    ) -> None:
        self.external_identity = external_identity
        self.principal = principal

    def get_external_identity(
        self, issuer: str, subject: str
    ) -> ExternalIdentity | None:
        if (
            self.external_identity is not None
            and self.external_identity.issuer == issuer
            and self.external_identity.subject == subject
        ):
            return self.external_identity
        return None

    def get_principal(self, principal_id: PrincipalId) -> Principal | None:
        if self.principal is not None and self.principal.id == principal_id:
            return self.principal
        return None


class FakeUnitOfWork:
    @contextmanager
    def __call__(self) -> Iterator[None]:
        yield


class FakeAuthenticationProvider:
    def __init__(
        self,
        identity: AuthenticatedExternalIdentity | None = None,
    ) -> None:
        self.identity = identity

    def authenticate(
        self,
        request: AuthenticationRequest,
    ) -> AuthenticatedExternalIdentity:
        if (
            request.id_token != "valid-token"
            or request.expected_nonce != "valid-nonce"
            or self.identity is None
        ):
            raise AuthenticationError("Authentication failed.")
        return self.identity


def make_external_identity() -> ExternalIdentity:
    return ExternalIdentity(
        issuer="https://identity.example.com",
        subject="user-123",
        principal_id=PrincipalId("principal-1"),
        created_at=CREATED_AT,
    )


def make_principal(
    status: PrincipalStatus = PrincipalStatus.ACTIVE,
) -> Principal:
    return Principal(
        id=PrincipalId("principal-1"),
        type=PrincipalType.HUMAN,
        status=status,
        created_at=CREATED_AT,
    )


def make_authenticated_identity() -> AuthenticatedExternalIdentity:
    return AuthenticatedExternalIdentity(
        issuer="https://identity.example.com",
        subject="user-123",
    )


def test_resolves_authenticated_identity_to_active_principal() -> None:
    principal = make_principal()
    repository = FakeIdentityRepository(
        external_identity=make_external_identity(),
        principal=principal,
    )
    service = IdentityResolutionApplicationService(
        repository,
        FakeUnitOfWork(),
    )

    result = service.resolve(make_authenticated_identity())

    assert result == principal


def test_rejects_unregistered_external_identity() -> None:
    service = IdentityResolutionApplicationService(
        FakeIdentityRepository(),
        FakeUnitOfWork(),
    )

    with pytest.raises(
        IdentityResolutionError,
        match="Authenticated identity is not registered.",
    ):
        service.resolve(make_authenticated_identity())


def test_rejects_external_identity_with_unknown_principal() -> None:
    repository = FakeIdentityRepository(
        external_identity=make_external_identity(),
    )
    service = IdentityResolutionApplicationService(
        repository,
        FakeUnitOfWork(),
    )

    with pytest.raises(
        IdentityResolutionError,
        match="External identity references an unknown principal.",
    ):
        service.resolve(make_authenticated_identity())


def test_rejects_disabled_principal() -> None:
    repository = FakeIdentityRepository(
        external_identity=make_external_identity(),
        principal=make_principal(PrincipalStatus.DISABLED),
    )
    service = IdentityResolutionApplicationService(
        repository,
        FakeUnitOfWork(),
    )

    with pytest.raises(
        IdentityResolutionError,
        match="Platform principal is disabled.",
    ):
        service.resolve(make_authenticated_identity())


def test_authentication_provider_returns_verified_identity() -> None:
    identity = make_authenticated_identity()
    provider: AuthenticationProvider = FakeAuthenticationProvider(identity)

    assert (
        provider.authenticate(
            AuthenticationRequest(
                id_token="valid-token",
                expected_nonce="valid-nonce",
            )
        )
        == identity
    )


def test_authentication_provider_rejects_invalid_credential() -> None:
    provider: AuthenticationProvider = FakeAuthenticationProvider(
        make_authenticated_identity()
    )

    with pytest.raises(AuthenticationError, match="Authentication failed."):
        provider.authenticate(
            AuthenticationRequest(
                id_token="invalid-token",
                expected_nonce="valid-nonce",
            )
        )


def test_authentication_provider_rejects_missing_identity() -> None:
    provider: AuthenticationProvider = FakeAuthenticationProvider()

    with pytest.raises(AuthenticationError, match="Authentication failed."):
        provider.authenticate(
            AuthenticationRequest(
                id_token="valid-token",
                expected_nonce="valid-nonce",
            )
        )
