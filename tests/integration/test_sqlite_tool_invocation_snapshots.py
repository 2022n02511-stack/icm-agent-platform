"""Integration tests for SQLite tool invocation snapshot persistence."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from icm_platform.domain.primitives import PrincipalId
from icm_platform.domain.tools import (
    ToolInvocationReservation,
    ToolInvocationSnapshot,
    ToolInvocationStatus,
)
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_reservations as reservations,
)
from icm_platform.infrastructure.persistence.repositories import (
    tool_invocation_snapshots as snapshots,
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
    db = SQLiteDatabase(tmp_path / "invocation-snapshots.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


@pytest.fixture
def repositories(database):
    """Create the reservation and snapshot repositories."""
    provider = database.connection_provider
    return (
        reservations.SQLiteToolInvocationReservationRepository(provider),
        snapshots.SQLiteToolInvocationSnapshotRepository(provider),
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


def make_snapshot(**overrides: object) -> ToolInvocationSnapshot:
    values: dict[str, object] = {
        "invocation_id": "invocation-1",
        "execution_id": "execution-1",
        "attempt_id": "attempt-1",
        "storage_ref": "sha256:abc123",
        "encryption_key_ref": "env://ICM_SNAPSHOT_KEY",
        "format_version": 1,
        "created_at": datetime(2026, 12, 29, tzinfo=UTC).isoformat(),
    }
    values.update(overrides)
    return ToolInvocationSnapshot(**values)


def test_create_and_get_snapshot(database, repositories) -> None:
    """Persist and retrieve encrypted snapshot metadata."""
    reservation_repository, snapshot_repository = repositories
    reservation = make_reservation()
    snapshot = make_snapshot()

    with SQLiteUnitOfWork(database)(write=True):
        create_parent_attempt(database)
        reservation_repository.create(reservation)
        snapshot_repository.create(snapshot)

    with SQLiteUnitOfWork(database)():
        persisted = snapshot_repository.get(snapshot.invocation_id)

    assert persisted == snapshot


def test_get_missing_snapshot_returns_none(database, repositories) -> None:
    """Missing snapshot metadata returns None."""
    _, snapshot_repository = repositories

    with SQLiteUnitOfWork(database)():
        persisted = snapshot_repository.get("missing-invocation")

    assert persisted is None


def test_snapshot_requires_existing_reservation(database, repositories) -> None:
    """The composite foreign key rejects an unknown reservation."""
    _, snapshot_repository = repositories

    with SQLiteUnitOfWork(database)(write=True):
        with pytest.raises(IntegrityError):
            snapshot_repository.create(make_snapshot())


def test_snapshot_cannot_be_created_twice(database, repositories) -> None:
    """The invocation primary key permits only one snapshot."""
    reservation_repository, snapshot_repository = repositories
    snapshot = make_snapshot()

    with SQLiteUnitOfWork(database)(write=True):
        create_parent_attempt(database)
        reservation_repository.create(make_reservation())
        snapshot_repository.create(snapshot)

        with pytest.raises(IntegrityError):
            snapshot_repository.create(snapshot)


def test_snapshot_scope_must_match_reservation(database, repositories) -> None:
    """The composite foreign key enforces execution and attempt ownership."""
    reservation_repository, snapshot_repository = repositories

    with SQLiteUnitOfWork(database)(write=True):
        create_parent_attempt(database)
        reservation_repository.create(make_reservation())

        with pytest.raises(IntegrityError):
            snapshot_repository.create(make_snapshot(execution_id="another-execution"))
