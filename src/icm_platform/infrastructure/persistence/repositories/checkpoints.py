"""SQLite repository for immutable checkpoint metadata."""

import json
from datetime import datetime
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.engine import Row

from icm_platform.domain.checkpoints import Checkpoint
from icm_platform.domain.primitives import (
    CheckpointId,
    ExecutionAttemptId,
    thaw_json,
)
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import checkpoints


class SQLiteCheckpointRepository:
    """Persist and retrieve immutable checkpoint metadata."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def get(self, checkpoint_id: CheckpointId) -> Checkpoint | None:
        """Retrieve a checkpoint by its stable identifier."""
        statement = select(checkpoints).where(checkpoints.c.id == checkpoint_id)
        row = self._connection_provider.connection.execute(statement).one_or_none()

        return None if row is None else self._to_domain(row)

    def save(self, checkpoint: Checkpoint) -> None:
        """Insert immutable checkpoint metadata."""
        values = {
            "id": str(checkpoint.id),
            "execution_id": str(checkpoint.execution_id),
            "attempt_id": str(checkpoint.attempt_id),
            "runtime_id": str(checkpoint.runtime_id),
            "created_at": checkpoint.created_at.isoformat(),
            "storage_ref": checkpoint.storage_ref,
            "content_digest": checkpoint.content_digest,
            "metadata": json.dumps(
                thaw_json(checkpoint.metadata),
                separators=(",", ":"),
                sort_keys=True,
            ),
        }

        self._connection_provider.connection.execute(
            insert(checkpoints).values(**values)
        )

    def list_by_attempt(
        self,
        attempt_id: ExecutionAttemptId,
    ) -> list[Checkpoint]:
        """List checkpoints for an attempt in deterministic order."""
        statement = (
            select(checkpoints)
            .where(checkpoints.c.attempt_id == attempt_id)
            .order_by(checkpoints.c.created_at, checkpoints.c.id)
        )
        rows = self._connection_provider.connection.execute(statement).all()

        return [self._to_domain(row) for row in rows]

    @staticmethod
    def _to_domain(row: Row[Any]) -> Checkpoint:
        """Reconstruct an immutable checkpoint domain object."""
        values = row._mapping

        return Checkpoint(
            id=values["id"],
            execution_id=values["execution_id"],
            attempt_id=values["attempt_id"],
            runtime_id=values["runtime_id"],
            created_at=datetime.fromisoformat(values["created_at"]),
            storage_ref=values["storage_ref"],
            content_digest=values["content_digest"],
            metadata=json.loads(values["metadata"]),
        )
