"""Application service for model provider and configuration registration."""

from contextlib import AbstractContextManager
from typing import Protocol

from icm_platform.domain.model_configs import (
    ModelConfigSnapshot,
    ModelProvider,
    ProviderStatus,
)
from icm_platform.domain.primitives import ModelConfigSnapshotId, ProviderId


class ModelConfigRepository(Protocol):
    """Persistence interface for model providers and configuration snapshots."""

    def get_provider(self, provider_id: ProviderId) -> ModelProvider | None: ...

    def save_provider(self, provider: ModelProvider) -> None: ...

    def get_snapshot(
        self, snapshot_id: ModelConfigSnapshotId
    ) -> ModelConfigSnapshot | None: ...

    def save_snapshot(self, snapshot: ModelConfigSnapshot) -> None: ...


class UnitOfWork(Protocol):
    """Transactional boundary."""

    def __call__(self) -> AbstractContextManager[None]: ...


class ModelConfigRegistrationApplicationService:
    """Register providers and create immutable model configuration snapshots."""

    def __init__(
        self,
        repository: ModelConfigRepository,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._repository = repository
        self._unit_of_work = unit_of_work

    def register_provider(self, provider: ModelProvider) -> ModelProvider:
        """Register a new model provider."""
        with self._unit_of_work():
            if self._repository.get_provider(provider.id) is not None:
                raise ValueError(f"Model provider already exists: {provider.id}")

            self._repository.save_provider(provider)
            return provider

    def create_snapshot(self, snapshot: ModelConfigSnapshot) -> ModelConfigSnapshot:
        """Persist an immutable configuration snapshot for an active provider."""
        with self._unit_of_work():
            provider = self._repository.get_provider(snapshot.provider_id)
            if provider is None:
                raise ValueError(f"Provider not found: {snapshot.provider_id}")

            if provider.status == ProviderStatus.ARCHIVED:
                raise ValueError(
                    "Cannot create a model configuration snapshot "
                    f"for archived provider: {provider.id}"
                )

            if self._repository.get_snapshot(snapshot.id) is not None:
                raise ValueError(
                    f"Model configuration snapshot already exists: {snapshot.id}"
                )

            self._repository.save_snapshot(snapshot)
            return snapshot

    def get_provider(self, provider_id: ProviderId) -> ModelProvider | None:
        """Retrieve a provider by ID."""
        with self._unit_of_work():
            return self._repository.get_provider(provider_id)

    def get_snapshot(
        self, snapshot_id: ModelConfigSnapshotId
    ) -> ModelConfigSnapshot | None:
        """Retrieve a configuration snapshot by ID."""
        with self._unit_of_work():
            return self._repository.get_snapshot(snapshot_id)
