"""Tests for SQLite database transactions and unit of work."""

import multiprocessing

import pytest
from sqlalchemy.exc import IntegrityError

from icm_platform.infrastructure.persistence.database import (
    SQLiteDatabase,
)
from icm_platform.infrastructure.persistence.unit_of_work import (
    SQLiteUnitOfWork,
)


def _hold_sqlite_write_transaction(
    database_path: str,
    entered,
    release,
) -> None:
    database = SQLiteDatabase(database_path)
    try:
        database.initialize()
        with SQLiteUnitOfWork(database)(write=True):
            entered.set()
            if not release.wait(timeout=10):
                raise TimeoutError("Timed out waiting to release write transaction.")
    finally:
        database.close()


def _enter_sqlite_write_transaction(
    database_path: str,
    attempting,
    entered,
) -> None:
    database = SQLiteDatabase(database_path)
    try:
        database.initialize()
        attempting.set()
        with SQLiteUnitOfWork(database)(write=True):
            entered.set()
    finally:
        database.close()


def _crash_during_sqlite_write_transaction(
    database_path: str,
    entered,
) -> None:
    import os

    database = SQLiteDatabase(database_path)
    database.initialize()

    with SQLiteUnitOfWork(database)(write=True) as connection:
        connection.exec_driver_sql(
            "INSERT INTO crash_test (value) VALUES (?)",
            ("uncommitted",),
        )
        entered.set()
        os._exit(1)


@pytest.fixture
def database(tmp_path):
    """Create a temporary SQLite database."""
    db = SQLiteDatabase(tmp_path / "test.db")
    db.initialize()
    yield db
    db.close()


def test_unit_of_work_commits_successful_transaction(database):
    """Changes are committed when the transaction succeeds."""
    with SQLiteUnitOfWork(database)() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE example (id INTEGER PRIMARY KEY, value TEXT NOT NULL)"
        )
        connection.exec_driver_sql(
            "INSERT INTO example (value) VALUES (?)",
            ("persisted",),
        )

    with database.connect() as connection:
        row = connection.exec_driver_sql(
            "SELECT value FROM example WHERE id = 1"
        ).fetchone()

    assert row is not None
    assert row._mapping["value"] == "persisted"


def test_unit_of_work_rolls_back_failed_transaction(database):
    """Changes are rolled back when the transaction fails."""
    with pytest.raises(RuntimeError, match="abort"):
        with SQLiteUnitOfWork(database)() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE example (id INTEGER PRIMARY KEY, value TEXT NOT NULL)"
            )
            connection.exec_driver_sql(
                "INSERT INTO example (value) VALUES (?)",
                ("not persisted",),
            )
            raise RuntimeError("abort")

    with database.connect() as connection:
        result = connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
            ("example",),
        ).fetchone()

    assert result is None


def test_unit_of_work_rolls_back_database_errors(database):
    """Database errors roll back the active transaction."""
    with pytest.raises(IntegrityError):
        with SQLiteUnitOfWork(database)() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE example (value TEXT NOT NULL UNIQUE)"
            )
            connection.exec_driver_sql(
                "INSERT INTO example (value) VALUES (?)",
                ("duplicate",),
            )
            connection.exec_driver_sql(
                "INSERT INTO example (value) VALUES (?)",
                ("duplicate",),
            )

    with database.connect() as connection:
        result = connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
            ("example",),
        ).fetchone()

    assert result is None


def test_database_creates_parent_directories(tmp_path):
    """The database creates missing parent directories."""
    path = tmp_path / "nested" / "data" / "test.db"
    database = SQLiteDatabase(path)

    try:
        database.initialize()
        assert path.is_file()
    finally:
        database.close()


def test_database_enables_foreign_keys(database):
    """Foreign-key constraints are enabled on SQLite connections."""
    with database.connect() as connection:
        result = connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one()

    assert result == 1


def test_unit_of_work_exposes_active_connection_through_provider(database):
    """Repositories can access the connection bound to the active transaction."""
    provider = database.connection_provider

    with SQLiteUnitOfWork(database)() as connection:
        assert provider.connection is connection


def test_connection_provider_rejects_access_outside_unit_of_work(database):
    """No repository connection is available outside a transaction."""
    with pytest.raises(RuntimeError, match="active transaction"):
        _ = database.connection_provider.connection


def test_connection_provider_is_cleared_after_successful_transaction(database):
    """The connection binding is removed after a successful transaction."""
    provider = database.connection_provider

    with SQLiteUnitOfWork(database)():
        assert provider.connection.in_transaction()

    with pytest.raises(RuntimeError, match="active transaction"):
        _ = provider.connection


def test_connection_provider_is_cleared_after_failed_transaction(database):
    """The connection binding is removed even when a transaction fails."""
    provider = database.connection_provider

    with pytest.raises(RuntimeError, match="abort"):
        with SQLiteUnitOfWork(database)():
            assert provider.connection.in_transaction()
            raise RuntimeError("abort")

    with pytest.raises(RuntimeError, match="active transaction"):
        _ = provider.connection


def test_connection_provider_rejects_nested_unit_of_work(database):
    """Nested unit-of-work bindings cannot replace an active connection."""
    unit_of_work = SQLiteUnitOfWork(database)
    provider = database.connection_provider

    with unit_of_work() as outer_connection:
        with pytest.raises(RuntimeError, match="already active"):
            with unit_of_work():
                pass

        assert provider.connection is outer_connection


def test_connection_provider_is_isolated_between_threads(database):
    """Different threads cannot access each other's transaction connections."""
    from concurrent.futures import ThreadPoolExecutor

    provider = database.connection_provider

    def read_connection():
        with pytest.raises(RuntimeError, match="active transaction"):
            _ = provider.connection

    with SQLiteUnitOfWork(database)():
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(read_connection).result()

        assert provider.connection.in_transaction()


def test_immediate_unit_of_work_acquires_write_reservation(database):
    """An immediate transaction reserves the SQLite writer slot at entry."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    entered = Event()
    release = Event()

    def hold_write_transaction():
        with SQLiteUnitOfWork(database)(write=True):
            entered.set()
            assert release.wait(timeout=5)

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(hold_write_transaction)

        try:
            assert entered.wait(timeout=5)

            # A second immediate transaction must wait for the first writer.
            second_entered = Event()

            def enter_second_transaction():
                with SQLiteUnitOfWork(database)(write=True):
                    second_entered.set()

            second_future = executor.submit(enter_second_transaction)
            assert not second_entered.wait(timeout=0.2)

            release.set()
            second_future.result(timeout=5)
            assert second_entered.is_set()
        finally:
            release.set()
            future.result(timeout=5)


def test_immediate_unit_of_work_serializes_writers_across_processes(
    tmp_path,
):
    """Separate processes serialize writes through SQLite file locking."""
    context = multiprocessing.get_context("spawn")
    database_path = tmp_path / "cross-process.db"

    database = SQLiteDatabase(database_path)
    database.initialize()
    database.close()

    first_entered = context.Event()
    release_first = context.Event()
    second_attempting = context.Event()
    second_entered = context.Event()

    first = context.Process(
        target=_hold_sqlite_write_transaction,
        args=(str(database_path), first_entered, release_first),
    )
    second = context.Process(
        target=_enter_sqlite_write_transaction,
        args=(str(database_path), second_attempting, second_entered),
    )

    first.start()
    try:
        assert first_entered.wait(timeout=10)

        second.start()
        assert second_attempting.wait(timeout=10)

        # The second process must wait for the first process's writer lock.
        assert not second_entered.wait(timeout=0.3)

        release_first.set()

        first.join(timeout=10)
        second.join(timeout=10)

        assert first.exitcode == 0
        assert second.exitcode == 0
        assert second_entered.is_set()
    finally:
        release_first.set()
        first.join(timeout=10)
        if second.is_alive():
            second.terminate()
            second.join(timeout=5)


def test_sqlite_recovers_after_process_crashes_during_write(tmp_path):
    """SQLite rolls back an uncommitted transaction after process death."""
    context = multiprocessing.get_context("spawn")
    database_path = tmp_path / "crash-recovery.db"

    database = SQLiteDatabase(database_path)
    database.initialize()

    with SQLiteUnitOfWork(database)(write=True) as connection:
        connection.exec_driver_sql("CREATE TABLE crash_test (value TEXT NOT NULL)")

    database.close()

    entered = context.Event()
    process = context.Process(
        target=_crash_during_sqlite_write_transaction,
        args=(str(database_path), entered),
    )

    process.start()
    assert entered.wait(timeout=10)
    process.join(timeout=10)

    assert process.exitcode == 1

    recovered_database = SQLiteDatabase(database_path)
    try:
        recovered_database.initialize()

        with recovered_database.connect() as connection:
            rows = connection.exec_driver_sql("SELECT value FROM crash_test").fetchall()

        assert rows == []
    finally:
        recovered_database.close()
