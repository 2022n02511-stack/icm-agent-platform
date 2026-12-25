"""SQLite repository for execution attempts."""

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Row

from icm_platform.domain.executions import ExecutionAttempt
from icm_platform.domain.primitives import ExecutionId
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import execution_attempts


class SQLiteExecutionAttemptRepository:
    """Persist and retrieve execution attempts using SQLite."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def list_by_execution(
        self,
        execution_id: ExecutionId,
    ) -> list[ExecutionAttempt]:
        """Return attempts for an execution in attempt-number order."""
        statement = (
            select(execution_attempts)
            .where(execution_attempts.c.execution_id == execution_id)
            .order_by(execution_attempts.c.attempt_number)
        )
        rows = self._connection_provider.connection.execute(statement).all()

        return [self._to_domain(row) for row in rows]

    def save(self, attempt: ExecutionAttempt) -> None:
        """Insert or update an execution attempt."""
        connection = self._connection_provider.connection

        values = {
            "id": str(attempt.id),
            "execution_id": str(attempt.execution_id),
            "attempt_number": attempt.attempt_number,
            "status": attempt.status.value,
            "created_at": attempt.created_at.isoformat(),
            "started_at": (
                attempt.started_at.isoformat()
                if attempt.started_at is not None
                else None
            ),
            "finished_at": (
                attempt.finished_at.isoformat()
                if attempt.finished_at is not None
                else None
            ),
            "recovered_from_attempt_id": (
                str(attempt.recovered_from_attempt_id)
                if attempt.recovered_from_attempt_id is not None
                else None
            ),
        }

        existing = connection.execute(
            select(execution_attempts.c.id).where(execution_attempts.c.id == attempt.id)
        ).one_or_none()

        if existing is None:
            connection.execute(execution_attempts.insert().values(**values))
        else:
            connection.execute(
                execution_attempts.update()
                .where(execution_attempts.c.id == attempt.id)
                .values(**values)
            )

    @staticmethod
    def _to_domain(row: Row[Any]) -> ExecutionAttempt:
        """Reconstruct an immutable execution attempt."""
        values = row._mapping

        return ExecutionAttempt(
            id=values["id"],
            execution_id=values["execution_id"],
            attempt_number=values["attempt_number"],
            status=values["status"],
            created_at=datetime.fromisoformat(values["created_at"]),
            started_at=(
                datetime.fromisoformat(values["started_at"])
                if values["started_at"] is not None
                else None
            ),
            finished_at=(
                datetime.fromisoformat(values["finished_at"])
                if values["finished_at"] is not None
                else None
            ),
            recovered_from_attempt_id=values["recovered_from_attempt_id"],
        )
