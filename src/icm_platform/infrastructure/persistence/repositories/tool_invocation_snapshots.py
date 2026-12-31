"""SQLite repository for encrypted tool invocation snapshot metadata."""

from datetime import datetime

from sqlalchemy import insert, select
from sqlalchemy.engine import Row

from icm_platform.domain.primitives import ToolInvocationId
from icm_platform.domain.tools import ToolInvocationSnapshot
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import (
    tool_invocation_snapshots,
)


class SQLiteToolInvocationSnapshotRepository:
    """Persist and retrieve immutable invocation snapshot metadata."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def get(
        self,
        invocation_id: ToolInvocationId,
    ) -> ToolInvocationSnapshot | None:
        """Retrieve snapshot metadata for an invocation."""
        statement = select(tool_invocation_snapshots).where(
            tool_invocation_snapshots.c.invocation_id == invocation_id
        )
        row = self._connection_provider.connection.execute(statement).one_or_none()

        return None if row is None else self._to_domain(row)

    def create(self, snapshot: ToolInvocationSnapshot) -> None:
        """Insert immutable snapshot metadata."""
        self._connection_provider.connection.execute(
            insert(tool_invocation_snapshots).values(
                invocation_id=str(snapshot.invocation_id),
                execution_id=str(snapshot.execution_id),
                attempt_id=str(snapshot.attempt_id),
                storage_ref=snapshot.storage_ref,
                encryption_key_ref=snapshot.encryption_key_ref,
                format_version=snapshot.format_version,
                created_at=snapshot.created_at.isoformat(),
            )
        )

    @staticmethod
    def _to_domain(row: Row[object]) -> ToolInvocationSnapshot:
        """Reconstruct immutable snapshot metadata."""
        values = row._mapping
        return ToolInvocationSnapshot(
            invocation_id=values["invocation_id"],
            execution_id=values["execution_id"],
            attempt_id=values["attempt_id"],
            storage_ref=values["storage_ref"],
            encryption_key_ref=values["encryption_key_ref"],
            format_version=values["format_version"],
            created_at=datetime.fromisoformat(values["created_at"]),
        )
