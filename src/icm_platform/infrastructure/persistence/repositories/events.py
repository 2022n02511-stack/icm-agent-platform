"""SQLite repository for execution events."""

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Row

from icm_platform.domain.events import ExecutionEvent
from icm_platform.domain.primitives import ExecutionId, thaw_json
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import execution_events


class SQLiteExecutionEventRepository:
    """Persist and retrieve execution events using SQLite."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def list_by_execution(
        self,
        execution_id: ExecutionId,
    ) -> list[ExecutionEvent]:
        """Return events for an execution in sequence order."""
        statement = (
            select(execution_events)
            .where(execution_events.c.execution_id == execution_id)
            .order_by(execution_events.c.sequence)
        )
        rows = self._connection_provider.connection.execute(statement).all()

        return [self._to_domain(row) for row in rows]

    def save(self, event: ExecutionEvent) -> None:
        """Insert or update an execution event."""
        connection = self._connection_provider.connection

        values = {
            "id": str(event.id),
            "execution_id": str(event.execution_id),
            "attempt_id": str(event.attempt_id),
            "correlation_id": (
                str(event.correlation_id) if event.correlation_id is not None else None
            ),
            "sequence": event.sequence,
            "event_type": event.event_type.value,
            "timestamp": event.timestamp.isoformat(),
            "payload": json.dumps(
                thaw_json(event.payload),
                separators=(",", ":"),
                sort_keys=True,
            ),
        }

        existing = connection.execute(
            select(execution_events).where(execution_events.c.id == event.id)
        ).one_or_none()

        if existing is not None:
            if dict(existing._mapping) != values:
                raise ValueError(
                    f"Execution events are append-only; event '{event.id}' "
                    "cannot be modified."
                )

            return

        connection.execute(execution_events.insert().values(**values))

    @staticmethod
    def _to_domain(row: Row[Any]) -> ExecutionEvent:
        """Reconstruct an immutable execution event."""
        values = row._mapping

        return ExecutionEvent(
            id=values["id"],
            execution_id=values["execution_id"],
            attempt_id=values["attempt_id"],
            correlation_id=values["correlation_id"],
            sequence=values["sequence"],
            event_type=values["event_type"],
            timestamp=datetime.fromisoformat(values["timestamp"]),
            payload=json.loads(values["payload"]),
        )
