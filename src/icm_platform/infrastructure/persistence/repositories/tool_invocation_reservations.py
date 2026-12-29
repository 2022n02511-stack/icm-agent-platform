"""SQLite repository for tool invocation reservations."""

from typing import Any

from sqlalchemy import select, update
from sqlalchemy.engine import Row

from icm_platform.domain.primitives import (
    ExecutionAttemptId,
    ExecutionId,
    ToolInvocationId,
)
from icm_platform.domain.tools import (
    ToolInvocationReservation,
    ToolInvocationStatus,
)
from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)
from icm_platform.infrastructure.persistence.tables import (
    tool_invocation_reservations,
)


class SQLiteToolInvocationReservationRepository:
    """Persist and retrieve tool invocation reservations."""

    def __init__(self, connection_provider: SQLiteConnectionProvider) -> None:
        self._connection_provider = connection_provider

    def get(
        self,
        reservation_id: ToolInvocationId,
    ) -> ToolInvocationReservation | None:
        """Retrieve a reservation by its identifier."""
        statement = select(tool_invocation_reservations).where(
            tool_invocation_reservations.c.id == reservation_id
        )
        row = self._connection_provider.connection.execute(statement).one_or_none()

        return None if row is None else self._to_domain(row)

    def list_unresolved_by_attempt(
        self,
        execution_id: ExecutionId,
        attempt_id: ExecutionAttemptId,
    ) -> list[ToolInvocationReservation]:
        """Return reservations that have not reached a terminal status."""
        statement = (
            select(tool_invocation_reservations)
            .where(
                tool_invocation_reservations.c.execution_id == execution_id,
                tool_invocation_reservations.c.attempt_id == attempt_id,
                tool_invocation_reservations.c.status == ToolInvocationStatus.RESERVED,
            )
            .order_by(tool_invocation_reservations.c.id)
        )
        rows = self._connection_provider.connection.execute(statement).all()

        return [self._to_domain(row) for row in rows]

    def create(self, reservation: ToolInvocationReservation) -> None:
        """Insert a new reserved invocation."""
        if reservation.status != ToolInvocationStatus.RESERVED:
            raise ValueError("New tool invocation reservations must be reserved.")

        self._connection_provider.connection.execute(
            tool_invocation_reservations.insert().values(
                id=str(reservation.id),
                execution_id=str(reservation.execution_id),
                attempt_id=str(reservation.attempt_id),
                correlation_id=str(reservation.correlation_id),
                status=reservation.status.value,
            )
        )

    def resolve(
        self,
        reservation_id: ToolInvocationId,
        status: ToolInvocationStatus,
    ) -> None:
        """Transition a reserved invocation to a terminal status."""
        if status == ToolInvocationStatus.RESERVED:
            raise ValueError("A reservation must resolve to a terminal status.")

        result = self._connection_provider.connection.execute(
            update(tool_invocation_reservations)
            .where(
                tool_invocation_reservations.c.id == reservation_id,
                tool_invocation_reservations.c.status == ToolInvocationStatus.RESERVED,
            )
            .values(status=status.value)
        )

        if result.rowcount != 1:
            raise ValueError(
                f"Tool invocation reservation '{reservation_id}' "
                "does not exist or is already resolved."
            )

    @staticmethod
    def _to_domain(row: Row[Any]) -> ToolInvocationReservation:
        """Reconstruct an immutable reservation."""
        values = row._mapping
        return ToolInvocationReservation(
            id=values["id"],
            execution_id=values["execution_id"],
            attempt_id=values["attempt_id"],
            correlation_id=values["correlation_id"],
            status=values["status"],
        )
