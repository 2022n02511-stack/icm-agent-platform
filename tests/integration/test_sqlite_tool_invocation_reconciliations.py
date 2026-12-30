"""Integration tests for SQLite tool invocation reconciliation persistence."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from icm_platform.domain.primitives import PrincipalId
from icm_platform.domain.tools import (
    ToolInvocationReconciliation,
    ToolInvocationReservation,
    ToolInvocationStatus,
)
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_reconciliations as reconciliations,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_reservations as reservations,
)
from icm_platform.infrastructure.persistence.tables import (
    execution_attempts,
    executions,
)
from icm_platform.infrastructure.persistence.tables.identities import principals
from icm_platform.infrastructure.persistence.unit_of_work import SQLiteUnitOfWork

INITIATED_BY = PrincipalId("principal-1")


@pytest.fixture
def database(tmp_path):
    """Create a SQLite database with the persistence schema."""
    db = SQLiteDatabase(tmp_path / "reconciliations.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repositories(database):
    """Create the reservation and reconciliation repositories."""
    provider = database.connection_provider
    return (
        reservations.SQLiteToolInvocationReservationRepository(provider),
        reconciliations.SQLiteToolInvocationReconciliationRepository(provider),
    )


def create_parent_attempt(database) -> None:
    """Create the execution and attempt required by the reservation foreign key."""
    connection = database.connection_provider.connection
    timestamp = datetime(2026, 12, 29, tzinfo=UTC).isoformat()

    connection.execute(
        principals.insert().values(
            id=INITIATED_BY,
            type="human",
            status="active",
            created_at=timestamp,
        )
    )

    connection.execute(
        executions.insert().values(
            id="execution-1",
            initiated_by_principal_id=INITIATED_BY,
            request="{}",
            created_at=timestamp,
            status="running",
            current_attempt_id=None,
        )
    )
    connection.execute(
        execution_attempts.insert().values(
            id="attempt-1",
            execution_id="execution-1",
            attempt_number=1,
            status="running",
            created_at=timestamp,
            started_at=timestamp,
            finished_at=None,
            recovered_from_attempt_id=None,
        )
    )


def make_reservation() -> ToolInvocationReservation:
    return ToolInvocationReservation(
        id="invocation-1",
        execution_id="execution-1",
        attempt_id="attempt-1",
        correlation_id="correlation-1",
        status=ToolInvocationStatus.RESERVED,
    )


def make_reconciliation(**overrides: object) -> ToolInvocationReconciliation:
    values: dict[str, object] = {
        "reservation_id": "invocation-1",
        "status": ToolInvocationStatus.SUCCEEDED,
        "reconciled_at": datetime(2026, 12, 29, tzinfo=UTC),
    }
    values.update(overrides)
    return ToolInvocationReconciliation(**values)


def test_create_and_get_reconciliation(database, repositories) -> None:
    """Persist and retrieve a reconciliation record."""
    reservations, reconciliations = repositories
    reservation = make_reservation()
    reconciliation = make_reconciliation()

    with SQLiteUnitOfWork(database)(write=True):
        # The referenced attempt must exist for the reservation.
        # This test inserts the reservation only after creating its parent.
        create_parent_attempt(database)
        reservations.create(reservation)
        reconciliations.create(reconciliation)

    with SQLiteUnitOfWork(database)():
        persisted = reconciliations.get(reservation.id)

    assert persisted == reconciliation


def test_reconciliation_requires_existing_reservation(
    database,
    repositories,
) -> None:
    """The foreign key rejects an unknown reservation."""
    _, reconciliations = repositories

    with SQLiteUnitOfWork(database)(write=True):
        with pytest.raises(IntegrityError):
            reconciliations.create(make_reconciliation())


def test_reconciliation_cannot_be_created_twice(
    database,
    repositories,
) -> None:
    """The reservation primary key permits only one reconciliation."""
    reservations, reconciliations = repositories
    reservation = make_reservation()

    with SQLiteUnitOfWork(database)(write=True):
        create_parent_attempt(database)
        reservations.create(reservation)
        reconciliations.create(make_reconciliation())

        with pytest.raises(IntegrityError):
            reconciliations.create(make_reconciliation())


def test_get_missing_reconciliation_returns_none(
    database,
    repositories,
) -> None:
    """Missing reconciliation records return None."""
    _, reconciliations = repositories

    with SQLiteUnitOfWork(database)():
        persisted = reconciliations.get("missing-invocation")

    assert persisted is None


def test_create_rejects_reserved_reconciliation(
    database,
    repositories,
) -> None:
    """The repository rejects non-terminal reconciliation records."""
    reservation_repository, reconciliation_repository = repositories
    reservation = make_reservation()
    reconciliation = ToolInvocationReconciliation.model_construct(
        reservation_id=reservation.id,
        status=ToolInvocationStatus.RESERVED,
        reconciled_at=datetime(2026, 12, 29, tzinfo=UTC),
    )

    with SQLiteUnitOfWork(database)(write=True):
        create_parent_attempt(database)
        reservation_repository.create(reservation)

        with pytest.raises(ValueError, match="terminal"):
            reconciliation_repository.create(reconciliation)
