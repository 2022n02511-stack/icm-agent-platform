"""Tests for model configuration registration application service."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest

from icm_platform.domain.model_configs import (
    ModelConfigSnapshot,
    ModelProvider,
    ProviderStatus,
)
from icm_platform.domain.primitives import ModelConfigSnapshotId, ProviderId

CREATED_AT = datetime(2026, 12, 26, tzinfo=UTC)


def make_provider(**overrides: object) -> ModelProvider:
    values: dict[str, object] = {
        "id": ProviderId("provider-1"),
        "name": "Groq",
        "created_at": CREATED_AT,
    }
    values.update(overrides)
    return ModelProvider(**values)


def make_snapshot(**overrides: object) -> ModelConfigSnapshot:
    values: dict[str, object] = {
        "id": ModelConfigSnapshotId("model-config-1"),
        "provider_id": ProviderId("provider-1"),
        "model_name": "openai/gpt-oss-20b",
        "parameters": {"temperature": 0.2},
        "credential_ref": "secret://providers/groq",
        "base_url": "https://api.groq.com/openai/v1",
        "created_at": CREATED_AT,
    }
    values.update(overrides)
    return ModelConfigSnapshot(**values)


class InMemoryModelConfigRepository:
    def __init__(self) -> None:
        self.providers: dict[ProviderId, ModelProvider] = {}
        self.snapshots: dict[ModelConfigSnapshotId, ModelConfigSnapshot] = {}

    def get_provider(self, provider_id: ProviderId) -> ModelProvider | None:
        return self.providers.get(provider_id)

    def save_provider(self, provider: ModelProvider) -> None:
        self.providers[provider.id] = provider

    def get_snapshot(
        self,
        snapshot_id: ModelConfigSnapshotId,
    ) -> ModelConfigSnapshot | None:
        return self.snapshots.get(snapshot_id)

    def save_snapshot(self, snapshot: ModelConfigSnapshot) -> None:
        if snapshot.id in self.snapshots:
            raise ValueError("Model configuration snapshot already exists.")
        self.snapshots[snapshot.id] = snapshot


class InMemoryUnitOfWork:
    def __init__(self, repository: InMemoryModelConfigRepository) -> None:
        self.repository = repository
        self.commits = 0
        self.rollbacks = 0

    @contextmanager
    def __call__(self) -> Iterator[None]:
        providers = self.repository.providers.copy()
        snapshots = self.repository.snapshots.copy()

        try:
            yield
        except Exception:
            self.repository.providers = providers
            self.repository.snapshots = snapshots
            self.rollbacks += 1
            raise
        else:
            self.commits += 1


@pytest.fixture
def application():
    from icm_platform.application.model_config_registration import (
        ModelConfigRegistrationApplicationService,
    )

    repository = InMemoryModelConfigRepository()
    unit_of_work = InMemoryUnitOfWork(repository)
    service = ModelConfigRegistrationApplicationService(
        repository,
        unit_of_work,
    )
    return service, repository, unit_of_work


def test_registers_provider(application) -> None:
    service, repository, unit_of_work = application
    provider = make_provider()

    registered = service.register_provider(provider)

    assert registered == provider
    assert repository.get_provider(provider.id) == provider
    assert unit_of_work.commits == 1


def test_rejects_duplicate_provider(application) -> None:
    service, repository, unit_of_work = application
    provider = make_provider()
    service.register_provider(provider)

    with pytest.raises(ValueError, match="already exists"):
        service.register_provider(provider)

    assert len(repository.providers) == 1
    assert unit_of_work.rollbacks == 1


def test_creates_snapshot_for_active_provider(application) -> None:
    service, repository, unit_of_work = application
    provider = make_provider()
    snapshot = make_snapshot()

    service.register_provider(provider)
    created = service.create_snapshot(snapshot)

    assert created == snapshot
    assert repository.get_snapshot(snapshot.id) == snapshot
    assert unit_of_work.commits == 2


def test_rejects_snapshot_for_unknown_provider(application) -> None:
    service, repository, unit_of_work = application
    snapshot = make_snapshot()

    with pytest.raises(ValueError, match="Provider not found"):
        service.create_snapshot(snapshot)

    assert repository.snapshots == {}
    assert unit_of_work.rollbacks == 1


def test_rejects_snapshot_for_archived_provider(application) -> None:
    service, repository, unit_of_work = application
    provider = make_provider(status=ProviderStatus.ARCHIVED)
    service.register_provider(provider)

    with pytest.raises(ValueError, match="archived"):
        service.create_snapshot(make_snapshot())

    assert repository.snapshots == {}
    assert unit_of_work.rollbacks == 1


def test_rejects_duplicate_snapshot_id(application) -> None:
    service, repository, unit_of_work = application
    provider = make_provider()
    snapshot = make_snapshot()
    service.register_provider(provider)
    service.create_snapshot(snapshot)

    changed = make_snapshot(model_name="different-model")

    with pytest.raises(ValueError, match="already exists"):
        service.create_snapshot(changed)

    assert repository.get_snapshot(snapshot.id) == snapshot
    assert unit_of_work.rollbacks == 1


def test_snapshot_for_different_provider_is_rejected(application) -> None:
    service, repository, unit_of_work = application
    service.register_provider(make_provider())

    snapshot = make_snapshot(provider_id=ProviderId("another-provider"))

    with pytest.raises(ValueError, match="Provider not found"):
        service.create_snapshot(snapshot)

    assert repository.snapshots == {}
    assert unit_of_work.rollbacks == 1


def test_retrieves_provider(application) -> None:
    service, repository, _ = application
    provider = make_provider()
    service.register_provider(provider)

    assert service.get_provider(provider.id) == provider
    assert service.get_provider(ProviderId("missing")) is None


def test_retrieves_snapshot(application) -> None:
    service, repository, _ = application
    provider = make_provider()
    snapshot = make_snapshot()
    service.register_provider(provider)
    service.create_snapshot(snapshot)

    assert service.get_snapshot(snapshot.id) == snapshot
    assert service.get_snapshot(ModelConfigSnapshotId("missing")) is None


def test_registering_provider_does_not_overwrite_existing_identity(
    application,
) -> None:
    service, repository, _ = application
    provider = make_provider()
    service.register_provider(provider)

    changed = make_provider(name="Different provider")

    with pytest.raises(ValueError, match="already exists"):
        service.register_provider(changed)

    assert repository.get_provider(provider.id) == provider
