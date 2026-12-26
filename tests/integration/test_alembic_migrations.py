"""Tests for Alembic database migrations."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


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

        tables = set(inspector.get_table_names())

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
        }.issubset(tables)

        with engine.connect() as connection:
            revision = connection.exec_driver_sql(
                "SELECT version_num FROM alembic_version"
            ).scalar_one()

        assert revision == "b89b22c1d428"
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
