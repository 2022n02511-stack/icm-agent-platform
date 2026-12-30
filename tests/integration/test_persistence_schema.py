"""Tests for the initial SQLAlchemy persistence schema."""

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from icm_platform.domain.primitives import PrincipalId
from icm_platform.infrastructure.persistence.database import SQLiteDatabase
from icm_platform.infrastructure.persistence.metadata import metadata
from icm_platform.infrastructure.persistence.tables import (
    agent_revisions,
    agents,
    execution_attempts,
    execution_events,
    executions,
    task_revisions,
    tasks,
)
from icm_platform.infrastructure.persistence.tables.identities import principals

INITIATED_BY = PrincipalId("principal-1")


@pytest.fixture
def database(tmp_path):
    """Create a database with the persistence schema."""
    db = SQLiteDatabase(tmp_path / "schema.db")
    metadata.create_all(db.engine)

    with db.engine.begin() as connection:
        connection.execute(
            principals.insert().values(
                id=INITIATED_BY,
                type="human",
                status="active",
                created_at="2026-12-25T12:00:00+00:00",
            )
        )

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
        "agents",
        "agent_revisions",
        "tasks",
        "task_revisions",
    }.issubset(table_names)


def test_attempt_number_is_unique_per_execution(database):
    """An execution cannot have duplicate attempt numbers."""
    with database.engine.begin() as connection:
        connection.execute(
            executions.insert().values(
                id="execution-1",
                initiated_by_principal_id=INITIATED_BY,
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
                initiated_by_principal_id=INITIATED_BY,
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
                initiated_by_principal_id=INITIATED_BY,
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


def test_agent_revision_references_existing_agent(database):
    with database.engine.begin() as connection:
        with pytest.raises(IntegrityError):
            connection.execute(
                agent_revisions.insert().values(
                    id="revision-1",
                    agent_id="missing-agent",
                    revision_number=1,
                    name="Test agent",
                    description=None,
                    runtime_id="runtime-1",
                    model_config_snapshot_id="config-1",
                    configuration="{}",
                    created_at="2026-12-25T12:00:00+00:00",
                )
            )


def test_agent_revision_number_is_unique_per_agent(database):
    with database.engine.begin() as connection:
        connection.execute(
            agents.insert().values(
                id="agent-1",
                created_at="2026-12-25T12:00:00+00:00",
                current_revision_id=None,
                status="active",
            )
        )
        values = {
            "agent_id": "agent-1",
            "revision_number": 1,
            "name": "Test agent",
            "description": None,
            "runtime_id": "runtime-1",
            "model_config_snapshot_id": "config-1",
            "configuration": "{}",
            "created_at": "2026-12-25T12:00:00+00:00",
        }
        connection.execute(agent_revisions.insert().values(id="revision-1", **values))

        with pytest.raises(IntegrityError):
            connection.execute(
                agent_revisions.insert().values(id="revision-2", **values)
            )


def test_task_revision_references_existing_task(database):
    with database.engine.begin() as connection:
        with pytest.raises(IntegrityError):
            connection.execute(
                task_revisions.insert().values(
                    id="revision-1",
                    task_id="missing-task",
                    revision_number=1,
                    name="Test task",
                    description=None,
                    instructions="Complete the task",
                    input_schema=None,
                    expected_output_schema=None,
                    constraints="[]",
                    created_at="2026-12-25T12:00:00+00:00",
                )
            )


def test_task_revision_number_is_unique_per_task(database):
    with database.engine.begin() as connection:
        connection.execute(
            tasks.insert().values(
                id="task-1",
                created_at="2026-12-25T12:00:00+00:00",
                current_revision_id=None,
                status="active",
            )
        )
        values = {
            "task_id": "task-1",
            "revision_number": 1,
            "name": "Test task",
            "description": None,
            "instructions": "Complete the task",
            "input_schema": None,
            "expected_output_schema": None,
            "constraints": "[]",
            "created_at": "2026-12-25T12:00:00+00:00",
        }
        connection.execute(task_revisions.insert().values(id="revision-1", **values))

        with pytest.raises(IntegrityError):
            connection.execute(
                task_revisions.insert().values(id="revision-2", **values)
            )


def test_event_cannot_reference_attempt_from_another_execution(database):
    """An event's attempt must belong to the same execution as the event."""
    with database.engine.begin() as connection:
        for execution_id in ("execution-1", "execution-2"):
            connection.execute(
                executions.insert().values(
                    id=execution_id,
                    initiated_by_principal_id=INITIATED_BY,
                    request="{}",
                    created_at="2026-12-25T12:00:00+00:00",
                    status="pending",
                )
            )

        connection.execute(
            execution_attempts.insert().values(
                id="attempt-2",
                execution_id="execution-2",
                attempt_number=1,
                status="pending",
                created_at="2026-12-25T12:00:00+00:00",
            )
        )

        with pytest.raises(IntegrityError):
            connection.execute(
                execution_events.insert().values(
                    id="event-cross-execution",
                    execution_id="execution-1",
                    attempt_id="attempt-2",
                    sequence=1,
                    event_type="attempt_started",
                    timestamp="2026-12-25T12:00:00+00:00",
                    payload="{}",
                )
            )


def test_execution_current_attempt_must_belong_to_same_execution(database):
    """An execution cannot reference another execution's attempt."""
    with database.engine.begin() as connection:
        for execution_id in ("execution-1", "execution-2"):
            connection.execute(
                executions.insert().values(
                    id=execution_id,
                    initiated_by_principal_id=INITIATED_BY,
                    request="{}",
                    created_at="2026-12-25T12:00:00+00:00",
                    status="pending",
                )
            )

        connection.execute(
            execution_attempts.insert().values(
                id="attempt-2",
                execution_id="execution-2",
                attempt_number=1,
                status="pending",
                created_at="2026-12-25T12:00:00+00:00",
            )
        )

        with pytest.raises(IntegrityError):
            connection.execute(
                executions.update()
                .where(executions.c.id == "execution-1")
                .values(current_attempt_id="attempt-2")
            )


def test_execution_current_attempt_must_exist(database):
    """An execution cannot reference a nonexistent attempt."""
    with database.engine.begin() as connection:
        connection.execute(
            executions.insert().values(
                id="execution-1",
                initiated_by_principal_id=INITIATED_BY,
                request="{}",
                created_at="2026-12-25T12:00:00+00:00",
                status="pending",
            )
        )

        with pytest.raises(IntegrityError):
            connection.execute(
                executions.update()
                .where(executions.c.id == "execution-1")
                .values(current_attempt_id="missing-attempt")
            )


def test_recovery_reference_must_belong_to_same_execution(database):
    """An attempt cannot recover from another execution's attempt."""
    with database.engine.begin() as connection:
        for execution_id in ("execution-1", "execution-2"):
            connection.execute(
                executions.insert().values(
                    id=execution_id,
                    initiated_by_principal_id=INITIATED_BY,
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
                status="interrupted",
                created_at="2026-12-25T12:00:00+00:00",
                finished_at="2026-12-25T12:01:00+00:00",
            )
        )
        connection.execute(
            execution_attempts.insert().values(
                id="attempt-2",
                execution_id="execution-2",
                attempt_number=1,
                status="interrupted",
                created_at="2026-12-25T12:00:00+00:00",
                finished_at="2026-12-25T12:01:00+00:00",
            )
        )

        with pytest.raises(IntegrityError):
            connection.execute(
                execution_attempts.insert().values(
                    id="attempt-3",
                    execution_id="execution-1",
                    attempt_number=2,
                    status="pending",
                    created_at="2026-12-25T12:02:00+00:00",
                    recovered_from_attempt_id="attempt-2",
                )
            )


def test_recovery_reference_accepts_attempt_from_same_execution(database):
    """A recovery attempt can reference an earlier attempt in its execution."""
    with database.engine.begin() as connection:
        connection.execute(
            executions.insert().values(
                id="execution-1",
                initiated_by_principal_id=INITIATED_BY,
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
                status="interrupted",
                created_at="2026-12-25T12:00:00+00:00",
                finished_at="2026-12-25T12:01:00+00:00",
            )
        )

        connection.execute(
            execution_attempts.insert().values(
                id="attempt-2",
                execution_id="execution-1",
                attempt_number=2,
                status="pending",
                created_at="2026-12-25T12:02:00+00:00",
                recovered_from_attempt_id="attempt-1",
            )
        )
