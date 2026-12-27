"""SQLite database connection management."""

from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import Connection

from icm_platform.infrastructure.persistence.connection_provider import (
    SQLiteConnectionProvider,
)


class SQLiteDatabase:
    """Manage SQLite database initialization and connections."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)

        self._engine: Engine = create_engine(
            f"sqlite:///{self._path}",
            connect_args={"check_same_thread": False},
        )
        self._connection_provider = SQLiteConnectionProvider()

        event.listen(self._engine, "connect", self._configure_connection)
        event.listen(self._engine, "begin", self._begin_transaction)

    @staticmethod
    def _configure_connection(
        dbapi_connection: object,
        connection_record: object,
    ) -> None:
        """Configure SQLite connection-level integrity and concurrency."""
        del connection_record

        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    def initialize(self) -> None:
        """Initialize the database connection and verify availability."""
        with self._engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")

    def connect(self) -> Connection:
        """Open a database connection."""
        return self._engine.connect()

    @property
    def engine(self) -> Engine:
        """Expose the engine for infrastructure components."""
        return self._engine

    def close(self) -> None:
        """Dispose of database connections."""
        self._engine.dispose()

    @staticmethod
    def _begin_transaction(connection: Connection) -> None:
        """Begin a transaction using its configured SQLite locking mode."""
        mode = connection.get_execution_options().get(
            "sqlite_begin_mode",
            "DEFERRED",
        )
        if mode not in {"DEFERRED", "IMMEDIATE"}:
            raise ValueError(f"Unsupported SQLite transaction mode: {mode}")

        connection.exec_driver_sql(f"BEGIN {mode}")

    @property
    def connection_provider(self) -> SQLiteConnectionProvider:
        """Expose the transaction-scoped connection provider."""
        return self._connection_provider
