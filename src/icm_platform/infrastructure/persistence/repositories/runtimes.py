"""SQLite repository for runtime identities and immutable revisions."""

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Row

from icm_platform.domain.primitives import RuntimeId, RuntimeRevisionId, thaw_json
from icm_platform.domain.runtimes import Runtime, RuntimeRevision
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import (
    runtime_revisions,
    runtimes,
)


class SQLiteRuntimeRepository:
    """Persist runtime identities and immutable revisions using SQLite."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def get(self, runtime_id: RuntimeId) -> Runtime | None:
        """Retrieve a runtime by its stable identifier."""
        statement = select(runtimes).where(runtimes.c.id == runtime_id)
        row = self._connection_provider.connection.execute(statement).one_or_none()

        if row is None:
            return None

        return self._to_runtime(row)

    def save(self, runtime: Runtime) -> None:
        """Insert or update a runtime identity."""
        connection = self._connection_provider.connection

        values = {
            "id": str(runtime.id),
            "created_at": runtime.created_at.isoformat(),
            "current_revision_id": (
                str(runtime.current_revision_id)
                if runtime.current_revision_id is not None
                else None
            ),
            "status": runtime.status.value,
        }

        existing = connection.execute(
            select(runtimes.c.id).where(runtimes.c.id == runtime.id)
        ).one_or_none()

        if existing is None:
            connection.execute(runtimes.insert().values(**values))
        else:
            connection.execute(
                runtimes.update().where(runtimes.c.id == runtime.id).values(**values)
            )

    def get_revision(
        self,
        revision_id: RuntimeRevisionId,
    ) -> RuntimeRevision | None:
        """Retrieve an exact immutable runtime revision."""
        statement = select(runtime_revisions).where(
            runtime_revisions.c.id == revision_id
        )
        row = self._connection_provider.connection.execute(statement).one_or_none()

        if row is None:
            return None

        return self._to_revision(row)

    def save_revision(self, revision: RuntimeRevision) -> None:
        """Insert a revision without permitting replacement."""
        values = {
            "id": str(revision.id),
            "runtime_id": str(revision.runtime_id),
            "revision_number": revision.revision_number,
            "adapter_name": revision.adapter_name,
            "adapter_version": revision.adapter_version,
            "configuration": json.dumps(
                thaw_json(revision.configuration),
                separators=(",", ":"),
                sort_keys=True,
            ),
            "created_at": revision.created_at.isoformat(),
        }

        self._connection_provider.connection.execute(
            runtime_revisions.insert().values(**values)
        )

    def list_revisions(self, runtime_id: RuntimeId) -> list[RuntimeRevision]:
        """List revisions in ascending revision-number order."""
        statement = (
            select(runtime_revisions)
            .where(runtime_revisions.c.runtime_id == runtime_id)
            .order_by(runtime_revisions.c.revision_number)
        )
        rows = self._connection_provider.connection.execute(statement)

        return [self._to_revision(row) for row in rows]

    @staticmethod
    def _to_runtime(row: Row[Any]) -> Runtime:
        values = row._mapping
        return Runtime(
            id=values["id"],
            created_at=datetime.fromisoformat(values["created_at"]),
            current_revision_id=values["current_revision_id"],
            status=values["status"],
        )

    @staticmethod
    def _to_revision(row: Row[Any]) -> RuntimeRevision:
        values = row._mapping
        return RuntimeRevision(
            id=values["id"],
            runtime_id=values["runtime_id"],
            revision_number=values["revision_number"],
            adapter_name=values["adapter_name"],
            adapter_version=values["adapter_version"],
            configuration=json.loads(values["configuration"]),
            created_at=datetime.fromisoformat(values["created_at"]),
        )
