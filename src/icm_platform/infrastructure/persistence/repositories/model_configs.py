"""SQLite repository for model providers and immutable configuration snapshots."""

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Row

from icm_platform.domain.model_configs import (
    ModelConfigSnapshot,
    ModelProvider,
)
from icm_platform.domain.primitives import (
    ModelConfigSnapshotId,
    ProviderId,
    thaw_json,
)
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import (
    model_config_snapshots,
    model_providers,
)


class SQLiteModelConfigRepository:
    """Persist model providers and immutable configuration snapshots."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def get_provider(self, provider_id: ProviderId) -> ModelProvider | None:
        """Retrieve a provider by its stable identifier."""
        statement = select(model_providers).where(model_providers.c.id == provider_id)
        row = self._connection_provider.connection.execute(statement).one_or_none()

        if row is None:
            return None

        return self._to_provider(row)

    def save_provider(self, provider: ModelProvider) -> None:
        """Insert or update a provider identity."""
        connection = self._connection_provider.connection

        values = {
            "id": str(provider.id),
            "name": provider.name,
            "created_at": provider.created_at.isoformat(),
            "status": provider.status.value,
        }

        existing = connection.execute(
            select(model_providers.c.id).where(model_providers.c.id == provider.id)
        ).one_or_none()

        if existing is None:
            connection.execute(model_providers.insert().values(**values))
        else:
            connection.execute(
                model_providers.update()
                .where(model_providers.c.id == provider.id)
                .values(**values)
            )

    def get_snapshot(
        self,
        snapshot_id: ModelConfigSnapshotId,
    ) -> ModelConfigSnapshot | None:
        """Retrieve an exact immutable model configuration snapshot."""
        statement = select(model_config_snapshots).where(
            model_config_snapshots.c.id == snapshot_id
        )
        row = self._connection_provider.connection.execute(statement).one_or_none()

        if row is None:
            return None

        return self._to_snapshot(row)

    def save_snapshot(self, snapshot: ModelConfigSnapshot) -> None:
        """Insert a snapshot without permitting replacement."""
        values = {
            "id": str(snapshot.id),
            "provider_id": str(snapshot.provider_id),
            "model_name": snapshot.model_name,
            "parameters": json.dumps(
                thaw_json(snapshot.parameters),
                separators=(",", ":"),
                sort_keys=True,
            ),
            "credential_ref": snapshot.credential_ref,
            "base_url": snapshot.base_url,
            "created_at": snapshot.created_at.isoformat(),
        }

        self._connection_provider.connection.execute(
            model_config_snapshots.insert().values(**values)
        )

    @staticmethod
    def _to_provider(row: Row[Any]) -> ModelProvider:
        values = row._mapping
        return ModelProvider(
            id=ProviderId(values["id"]),
            name=values["name"],
            created_at=datetime.fromisoformat(values["created_at"]),
            status=values["status"],
        )

    @staticmethod
    def _to_snapshot(row: Row[Any]) -> ModelConfigSnapshot:
        values = row._mapping
        return ModelConfigSnapshot(
            id=ModelConfigSnapshotId(values["id"]),
            provider_id=ProviderId(values["provider_id"]),
            model_name=values["model_name"],
            parameters=json.loads(values["parameters"]),
            credential_ref=values["credential_ref"],
            base_url=values["base_url"],
            created_at=datetime.fromisoformat(values["created_at"]),
        )
