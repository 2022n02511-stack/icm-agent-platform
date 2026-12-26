"""Tests for SQLite model configuration persistence."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from icm_platform.domain.model_configs import (
    ModelConfigSnapshot,
    ModelProvider,
    ProviderStatus,
)
from icm_platform.domain.primitives import ModelConfigSnapshotId, ProviderId
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories.model_configs import (
    SQLiteModelConfigRepository,
)
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork

CREATED_AT = datetime(2026, 12, 26, tzinfo=UTC)


@pytest.fixture
def database(tmp_path):
    db = SQLiteDatabase(tmp_path / "model-configs.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repository(database):
    return SQLiteModelConfigRepository(database.connection_provider)


@pytest.fixture
def provider():
    return ModelProvider(
        id=ProviderId("provider-1"),
        name="Groq",
        created_at=CREATED_AT,
    )


@pytest.fixture
def snapshot():
    return ModelConfigSnapshot(
        id=ModelConfigSnapshotId("model-config-1"),
        provider_id=ProviderId("provider-1"),
        model_name="openai/gpt-oss-20b",
        parameters={
            "temperature": 0.2,
            "nested": {"enabled": True},
        },
        credential_ref="secret://providers/groq",
        base_url="https://api.groq.com/openai/v1",
        created_at=CREATED_AT,
    )


def test_saves_and_retrieves_provider(database, repository, provider):
    with SQLiteUnitOfWork(database)():
        repository.save_provider(provider)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_provider(provider.id)

    assert restored == provider


def test_get_provider_returns_none_for_missing_provider(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get_provider(ProviderId("missing")) is None


def test_save_provider_updates_identity(database, repository, provider):
    updated = provider.model_copy(update={"status": ProviderStatus.ARCHIVED})

    with SQLiteUnitOfWork(database)():
        repository.save_provider(provider)
        repository.save_provider(updated)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_provider(provider.id)

    assert restored == updated


def test_saves_and_retrieves_snapshot(
    database,
    repository,
    provider,
    snapshot,
):
    with SQLiteUnitOfWork(database)():
        repository.save_provider(provider)
        repository.save_snapshot(snapshot)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_snapshot(snapshot.id)

    assert restored == snapshot
    assert restored.credential_ref == "secret://providers/groq"
    assert restored.base_url == "https://api.groq.com/openai/v1"


def test_get_snapshot_returns_none_for_missing_snapshot(database, repository):
    with SQLiteUnitOfWork(database)():
        assert repository.get_snapshot(ModelConfigSnapshotId("missing")) is None


def test_snapshot_parameters_remain_deeply_frozen(
    database,
    repository,
    provider,
    snapshot,
):
    with SQLiteUnitOfWork(database)():
        repository.save_provider(provider)
        repository.save_snapshot(snapshot)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_snapshot(snapshot.id)

    assert restored is not None
    assert restored.parameters["temperature"] == 0.2
    assert restored.parameters["nested"]["enabled"] is True
    with pytest.raises(TypeError):
        restored.parameters["temperature"] = 0.9


def test_rejects_snapshot_for_missing_provider(
    database,
    repository,
    snapshot,
):
    with SQLiteUnitOfWork(database)():
        with pytest.raises(IntegrityError):
            repository.save_snapshot(snapshot)


def test_rejects_duplicate_snapshot_id(
    database,
    repository,
    provider,
    snapshot,
):
    changed = snapshot.model_copy(update={"model_name": "different-model"})

    with SQLiteUnitOfWork(database)():
        repository.save_provider(provider)
        repository.save_snapshot(snapshot)

        with pytest.raises(IntegrityError):
            repository.save_snapshot(changed)


def test_snapshot_cannot_be_overwritten(
    database,
    repository,
    provider,
    snapshot,
):
    changed = snapshot.model_copy(update={"model_name": "different-model"})

    with SQLiteUnitOfWork(database)():
        repository.save_provider(provider)
        repository.save_snapshot(snapshot)

        with pytest.raises(IntegrityError):
            repository.save_snapshot(changed)

    with SQLiteUnitOfWork(database)():
        restored = repository.get_snapshot(snapshot.id)

    assert restored == snapshot


def test_repository_requires_active_transaction(
    database,
    repository,
    provider,
    snapshot,
):
    with pytest.raises(RuntimeError, match="active transaction"):
        repository.save_provider(provider)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get_provider(provider.id)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.save_snapshot(snapshot)

    with pytest.raises(RuntimeError, match="active transaction"):
        repository.get_snapshot(snapshot.id)
