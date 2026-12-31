"""Tests for SQLite platform identity persistence."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from icm_platform.application.identity_resolution import (
    AuthenticatedExternalIdentity,
    IdentityResolutionApplicationService,
)
from icm_platform.domain.identities import (
    ExternalIdentity,
    Principal,
    PrincipalStatus,
    PrincipalType,
)
from icm_platform.domain.primitives import PrincipalId
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories.identities import (
    SQLiteIdentityRepository,
)
from icm_platform.infrastructure.persistence.unit_of_work import (
    SQLiteUnitOfWork,
)

CREATED_AT = datetime(2026, 12, 29, tzinfo=UTC)


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "identities.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repository(database):
    return SQLiteIdentityRepository(database.connection_provider)


@pytest.fixture
def principal():
    return Principal(
        id=PrincipalId("principal-1"),
        type=PrincipalType.HUMAN,
        created_at=CREATED_AT,
    )


@pytest.fixture
def external_identity():
    return ExternalIdentity(
        issuer="https://identity.example.com",
        subject="user-123",
        principal_id=PrincipalId("principal-1"),
        created_at=CREATED_AT,
    )


def test_saves_and_retrieves_principal(database, repository, principal):
    with SQLiteUnitOfWork(database)():
        repository.save_principal(principal)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_principal(principal.id)

    assert restored == principal


def test_get_principal_returns_none_for_missing_principal(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get_principal(PrincipalId("missing")) is None


def test_rejects_duplicate_principal_id(database, repository, principal):
    with SQLiteUnitOfWork(database)():
        repository.save_principal(principal)

        with pytest.raises(IntegrityError):
            repository.save_principal(principal)


def test_updates_principal_status(database, repository, principal):
    disabled = principal.model_copy(update={"status": PrincipalStatus.DISABLED})

    with SQLiteUnitOfWork(database)():
        repository.save_principal(principal)
        repository.update_principal(disabled)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_principal(principal.id)

    assert restored == disabled


def test_update_principal_rejects_missing_principal(
    database,
    repository,
    principal,
):
    with SQLiteUnitOfWork(database)():
        with pytest.raises(ValueError, match="does not exist"):
            repository.update_principal(principal)


@pytest.mark.parametrize(
    "changes",
    [
        {"type": PrincipalType.SERVICE},
        {"created_at": datetime(2026, 12, 30, tzinfo=UTC)},
    ],
)
def test_update_principal_rejects_identity_changes(
    database,
    repository,
    principal,
    changes,
):
    changed = principal.model_copy(
        update={"status": PrincipalStatus.DISABLED, **changes}
    )

    with SQLiteUnitOfWork(database)():
        repository.save_principal(principal)

        with pytest.raises(ValueError, match="cannot change its identity"):
            repository.update_principal(changed)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_principal(principal.id)

    assert restored == principal


def test_saves_and_retrieves_external_identity(
    database,
    repository,
    principal,
    external_identity,
):
    with SQLiteUnitOfWork(database)():
        repository.save_principal(principal)
        repository.save_external_identity(external_identity)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_external_identity(
            external_identity.issuer,
            external_identity.subject,
        )

    assert restored == external_identity


def test_get_external_identity_returns_none_for_missing_mapping(
    database,
    repository,
):
    with SQLiteUnitOfWork(database)():
        assert (
            repository.get_external_identity(
                "https://identity.example.com",
                "missing",
            )
            is None
        )


def test_rejects_duplicate_external_identity_mapping(
    database,
    repository,
    principal,
    external_identity,
):
    with SQLiteUnitOfWork(database)():
        repository.save_principal(principal)
        repository.save_external_identity(external_identity)

        with pytest.raises(IntegrityError):
            repository.save_external_identity(external_identity)


def test_external_identity_cannot_be_remapped(
    database,
    repository,
    principal,
    external_identity,
):
    second_principal = Principal(
        id=PrincipalId("principal-2"),
        type=PrincipalType.HUMAN,
        created_at=CREATED_AT,
    )
    remapped = external_identity.model_copy(
        update={"principal_id": second_principal.id}
    )

    with SQLiteUnitOfWork(database)():
        repository.save_principal(principal)
        repository.save_principal(second_principal)
        repository.save_external_identity(external_identity)

        with pytest.raises(IntegrityError):
            repository.save_external_identity(remapped)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_external_identity(
            external_identity.issuer,
            external_identity.subject,
        )

    assert restored == external_identity


def test_multiple_external_identities_can_map_to_one_principal(
    database,
    repository,
    principal,
    external_identity,
):
    second_identity = ExternalIdentity(
        issuer="https://another-identity.example.com",
        subject="another-user",
        principal_id=principal.id,
        created_at=CREATED_AT,
    )

    with SQLiteUnitOfWork(database)():
        repository.save_principal(principal)
        repository.save_external_identity(external_identity)
        repository.save_external_identity(second_identity)

    with SQLiteUnitOfWork(database)():
        first = repository.get_external_identity(
            external_identity.issuer,
            external_identity.subject,
        )
        second = repository.get_external_identity(
            second_identity.issuer,
            second_identity.subject,
        )

    assert first == external_identity
    assert second == second_identity
    assert first.principal_id == second.principal_id


def test_rejects_external_identity_for_missing_principal(
    database,
    repository,
    external_identity,
):
    with SQLiteUnitOfWork(database)():
        with pytest.raises(IntegrityError):
            repository.save_external_identity(external_identity)


def test_resolves_authenticated_identity_with_sqlite_repository(
    database,
    repository,
    principal,
    external_identity,
) -> None:
    with SQLiteUnitOfWork(database)():
        repository.save_principal(principal)
        repository.save_external_identity(external_identity)

    service = IdentityResolutionApplicationService(
        repository,
        SQLiteUnitOfWork(database),
    )

    resolved = service.resolve(
        AuthenticatedExternalIdentity(
            issuer=external_identity.issuer,
            subject=external_identity.subject,
        )
    )

    assert resolved == principal
