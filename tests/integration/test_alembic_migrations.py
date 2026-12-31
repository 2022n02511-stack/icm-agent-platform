"""Tests for Alembic database migrations."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, insert, inspect, update
from sqlalchemy.exc import IntegrityError

from icm_platform.infrastructure.persistence.tables.executions import (
    execution_attempts,
    executions,
)


def test_fresh_database_migrates_to_head(tmp_path: Path) -> None:
    """A fresh SQLite database receives the complete persistence schema."""
    database_path = tmp_path / "fresh.db"
    database_url = f"sqlite:///{database_path}"

    project_root = Path(__file__).resolve().parents[2]
    config = Config(str(project_root / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url)

    command.upgrade(config, "head")

    engine = create_engine(database_url)

    try:
        inspector = inspect(engine)
        event_foreign_keys = inspector.get_foreign_keys("execution_events")

        assert any(
            foreign_key["constrained_columns"] == ["execution_id", "attempt_id"]
            and foreign_key["referred_table"] == "execution_attempts"
            and foreign_key["referred_columns"] == ["execution_id", "id"]
            for foreign_key in event_foreign_keys
        )

        attempt_foreign_keys = inspector.get_foreign_keys("execution_attempts")
        execution_foreign_keys = inspector.get_foreign_keys("executions")

        assert any(
            foreign_key["constrained_columns"]
            == ["execution_id", "recovered_from_attempt_id"]
            and foreign_key["referred_table"] == "execution_attempts"
            and foreign_key["referred_columns"] == ["execution_id", "id"]
            for foreign_key in attempt_foreign_keys
        )

        assert any(
            foreign_key["constrained_columns"] == ["id", "current_attempt_id"]
            and foreign_key["referred_table"] == "execution_attempts"
            and foreign_key["referred_columns"] == ["execution_id", "id"]
            for foreign_key in execution_foreign_keys
        )

        revision_columns = {
            column["name"]: column
            for column in inspector.get_columns("agent_revisions")
        }
        assert "tool_grants" in revision_columns
        assert not revision_columns["tool_grants"]["nullable"]

        tables = set(inspector.get_table_names())

        assert {"principals", "external_identities"}.issubset(tables)

        principal_foreign_keys = inspector.get_foreign_keys("external_identities")
        assert any(
            foreign_key["constrained_columns"] == ["principal_id"]
            and foreign_key["referred_table"] == "principals"
            and foreign_key["referred_columns"] == ["id"]
            and foreign_key["options"].get("ondelete") == "RESTRICT"
            for foreign_key in principal_foreign_keys
        )

        external_identity_primary_key = inspector.get_pk_constraint(
            "external_identities"
        )
        assert external_identity_primary_key["constrained_columns"] == [
            "issuer",
            "subject",
        ]

        workspace_columns = {
            column["name"]: column for column in inspector.get_columns("workspaces")
        }
        assert not workspace_columns["founding_owner_principal_id"]["nullable"]

        workspace_foreign_keys = inspector.get_foreign_keys("workspaces")
        assert any(
            foreign_key["constrained_columns"] == ["founding_owner_principal_id"]
            and foreign_key["referred_table"] == "principals"
            and foreign_key["referred_columns"] == ["id"]
            and foreign_key["options"].get("ondelete") == "RESTRICT"
            for foreign_key in workspace_foreign_keys
        )

        execution_columns = {
            column["name"]: column for column in inspector.get_columns("executions")
        }
        assert not execution_columns["initiated_by_principal_id"]["nullable"]

        assert {
            "executions",
            "execution_attempts",
            "execution_events",
            "alembic_version",
            "agents",
            "agent_revisions",
            "tasks",
            "task_revisions",
            "workspaces",
            "workspace_snapshots",
            "workspace_snapshot_files",
            "artifacts",
            "runtime_revisions",
            "runtimes",
            "model_providers",
            "model_config_snapshots",
            "tools",
        }.issubset(tables)

        with engine.connect() as connection:
            revision = connection.exec_driver_sql(
                "SELECT version_num FROM alembic_version"
            ).scalar_one()

        assert revision == "059f3dc30131"
    finally:
        engine.dispose()


def test_workspace_migration_can_be_downgraded(tmp_path: Path) -> None:
    database_path = tmp_path / "downgrade.db"
    database_url = f"sqlite:///{database_path}"

    project_root = Path(__file__).resolve().parents[2]
    config = Config(str(project_root / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url)

    command.upgrade(config, "head")
    command.downgrade(config, "925894284cb0")

    engine = create_engine(database_url)
    try:
        tables = set(inspect(engine).get_table_names())

        assert "workspaces" not in tables
        assert "workspace_snapshots" not in tables
        assert "workspace_snapshot_files" not in tables
        assert "agents" in tables
        assert "tasks" in tables
        assert "executions" in tables
        assert "runtimes" not in tables
        assert "runtime_revisions" not in tables
        assert "model_providers" not in tables
        assert "model_config_snapshots" not in tables
    finally:
        engine.dispose()


def test_execution_attempt_ownership_migration_upgrade_and_downgrade(
    tmp_path: Path,
) -> None:
    """Ownership constraints are added and removed correctly."""
    database_path = tmp_path / "attempt-ownership.db"
    database_url = f"sqlite:///{database_path}"

    project_root = Path(__file__).resolve().parents[2]
    config = Config(str(project_root / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url)

    # Start from the migration immediately before the new constraints.
    command.upgrade(config, "b89b22c1d428")

    engine = create_engine(database_url)
    event.listen(
        engine,
        "connect",
        lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"),
    )

    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                """
                INSERT INTO executions (id, request, created_at, status)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (
                        "execution-1",
                        "{}",
                        "2026-12-25T12:00:00+00:00",
                        "pending",
                    ),
                    (
                        "execution-2",
                        "{}",
                        "2026-12-25T12:00:00+00:00",
                        "pending",
                    ),
                ],
            )
            connection.execute(
                insert(execution_attempts),
                [
                    {
                        "id": "attempt-1",
                        "execution_id": "execution-1",
                        "attempt_number": 1,
                        "status": "pending",
                        "created_at": "2026-12-25T12:00:00+00:00",
                    },
                    {
                        "id": "attempt-2",
                        "execution_id": "execution-2",
                        "attempt_number": 1,
                        "status": "pending",
                        "created_at": "2026-12-25T12:00:00+00:00",
                    },
                ],
            )

        # Apply the new ownership constraints to existing data.
        command.upgrade(config, "e4015f8e6180")

        with engine.begin() as connection:
            # A valid current-attempt reference remains accepted.
            connection.execute(
                update(executions)
                .where(executions.c.id == "execution-1")
                .values(current_attempt_id="attempt-1")
            )

        # Cross-execution current-attempt references must be rejected.
        with engine.begin() as connection:
            try:
                with pytest.raises(IntegrityError):
                    connection.execute(
                        update(executions)
                        .where(executions.c.id == "execution-1")
                        .values(current_attempt_id="attempt-2")
                    )
            finally:
                # Restore the valid value if the constraint was absent.
                connection.execute(
                    update(executions)
                    .where(executions.c.id == "execution-1")
                    .values(current_attempt_id="attempt-1")
                )

        # Downgrade should remove both new constraints.
        command.downgrade(config, "b89b22c1d428")

        with engine.begin() as connection:
            # The previously invalid cross-execution reference is now allowed.
            connection.execute(
                update(executions)
                .where(executions.c.id == "execution-1")
                .values(current_attempt_id="attempt-2")
            )

        inspector = inspect(engine)
        execution_foreign_keys = inspector.get_foreign_keys("executions")
        attempt_foreign_keys = inspector.get_foreign_keys("execution_attempts")

        assert not any(
            foreign_key["name"] == "fk_execution_current_attempt"
            for foreign_key in execution_foreign_keys
        )
        assert not any(
            foreign_key["name"] == "fk_execution_attempt_recovered_from"
            for foreign_key in attempt_foreign_keys
        )
    finally:
        engine.dispose()


def test_identity_migration_enforces_external_identity_constraints(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "identities.db"
    database_url = f"sqlite:///{database_path}"

    project_root = Path(__file__).resolve().parents[2]
    config = Config(str(project_root / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url)

    command.upgrade(config, "head")

    engine = create_engine(database_url)
    event.listen(
        engine,
        "connect",
        lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"),
    )

    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                """
                INSERT INTO principals (id, type, status, created_at)
                VALUES ('principal-1', 'human', 'active', '2026-12-29T00:00:00+00:00')
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO external_identities
                    (issuer, subject, principal_id, created_at)
                VALUES
                    ('https://identity.example.com', 'user-1', 'principal-1',
                     '2026-12-29T00:00:00+00:00')
                """
            )

        with engine.begin() as connection:
            with pytest.raises(IntegrityError):
                connection.exec_driver_sql(
                    """
                    INSERT INTO external_identities
                        (issuer, subject, principal_id, created_at)
                    VALUES
                        ('https://identity.example.com', 'user-1', 'principal-1',
                         '2026-12-29T00:00:00+00:00')
                    """
                )

        with engine.begin() as connection:
            with pytest.raises(IntegrityError):
                connection.exec_driver_sql(
                    """
                    INSERT INTO external_identities
                        (issuer, subject, principal_id, created_at)
                    VALUES
                        ('https://identity.example.com', 'user-2', 'missing-principal',
                         '2026-12-29T00:00:00+00:00')
                    """
                )

    finally:
        engine.dispose()
