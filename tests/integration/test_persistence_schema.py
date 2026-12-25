"""Tests for the initial SQLAlchemy persistence schema."""

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.tables import (
    execution_attempts,
    execution_events,
    executions,
)


@pytest.fixture
def database(tmp_path):
    """Create a database with the persistence schema."""
    db = SQLiteDatabase(tmp_path / "schema.db")
    metadata.create_all(db.engine)
    yield db
    db.close()


def test_schema_creates_all_persistence_tables(database):
    """All initial persistence tables are created."""
    with database.engine.connect() as connection:
        table_names = set(inspect(connection).get_table_names())

    assert {
        "executions",
        "execution_attempts",
        "execution_events",
    }.issubset(table_names)


def test_attempt_number_is_unique_per_execution(database):
    """An execution cannot have duplicate attempt numbers."""
    with database.engine.begin() as connection:
        connection.execute(
            executions.insert().values(
                id="execution-1",
                request="{}",
                created_at="2026-12-25T12:00:00+00:00",
                status="pending",
            )
        )
        connection.execute(
            execution_attempts.insert().values(
                id="attempt-1",
                execution_id="execution-1",
                attempt_number=1,
                status="pending",
                created_at="2026-12-25T12:00:00+00:00",
            )
        )

        with pytest.raises(IntegrityError):
            connection.execute(
                execution_attempts.insert().values(
                    id="attempt-2",
                    execution_id="execution-1",
                    attempt_number=1,
                    status="pending",
                    created_at="2026-12-25T12:01:00+00:00",
                )
            )


def test_event_sequence_is_unique_per_execution(database):
    """An execution cannot have duplicate event sequence numbers."""
    with database.engine.begin() as connection:
        connection.execute(
            executions.insert().values(
                id="execution-1",
                request="{}",
                created_at="2026-12-25T12:00:00+00:00",
                status="pending",
            )
        )
        connection.execute(
            execution_attempts.insert().values(
                id="attempt-1",
                execution_id="execution-1",
                attempt_number=1,
                status="pending",
                created_at="2026-12-25T12:00:00+00:00",
            )
        )
        connection.execute(
            execution_events.insert().values(
                id="event-1",
                execution_id="execution-1",
                attempt_id="attempt-1",
                sequence=1,
                event_type="attempt_started",
                timestamp="2026-12-25T12:00:00+00:00",
                payload="{}",
            )
        )

        with pytest.raises(IntegrityError):
            connection.execute(
                execution_events.insert().values(
                    id="event-2",
                    execution_id="execution-1",
                    attempt_id="attempt-1",
                    sequence=1,
                    event_type="output",
                    timestamp="2026-12-25T12:01:00+00:00",
                    payload="{}",
                )
            )


def test_attempt_references_execution(database):
    """Attempts must reference an existing execution."""
    with database.engine.begin() as connection:
        with pytest.raises(IntegrityError):
            connection.execute(
                execution_attempts.insert().values(
                    id="attempt-1",
                    execution_id="missing-execution",
                    attempt_number=1,
                    status="pending",
                    created_at="2026-12-25T12:00:00+00:00",
                )
            )


def test_event_references_existing_attempt(database):
    """Events must reference an existing execution and attempt."""
    with database.engine.begin() as connection:
        connection.execute(
            executions.insert().values(
                id="execution-1",
                request="{}",
                created_at="2026-12-25T12:00:00+00:00",
                status="pending",
            )
        )

        with pytest.raises(IntegrityError):
            connection.execute(
                execution_events.insert().values(
                    id="event-1",
                    execution_id="execution-1",
                    attempt_id="missing-attempt",
                    sequence=1,
                    event_type="attempt_started",
                    timestamp="2026-12-25T12:00:00+00:00",
                    payload="{}",
                )
            )
