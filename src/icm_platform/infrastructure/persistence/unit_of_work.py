"""Transactional unit of work for SQLite."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.engine import Connection

from icm_platform.infrastructure.persistence.database import SQLiteDatabase


class SQLiteUnitOfWork:
    """Provide an atomic transaction boundary."""

    def __init__(self, database: SQLiteDatabase) -> None:
        self._database = database

    @contextmanager
    def __call__(self, *, write: bool = False) -> Iterator[Connection]:
        """Commit on success, roll back on failure, and clear connection binding."""
        with self._database.engine.connect() as connection:
            connection = connection.execution_options(
                sqlite_begin_mode="IMMEDIATE" if write else "DEFERRED"
            )

            with connection.begin():
                token = self._database.connection_provider.bind(connection)

                try:
                    yield connection
                finally:
                    self._database.connection_provider.reset(token)
