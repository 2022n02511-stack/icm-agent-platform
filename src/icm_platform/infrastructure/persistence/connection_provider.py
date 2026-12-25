"""Transaction-scoped database connection access."""

from contextvars import ContextVar, Token

from sqlalchemy.engine import Connection


class SQLiteConnectionProvider:
    """Expose the connection bound to the current execution context."""

    def __init__(self) -> None:
        self._connection: ContextVar[Connection | None] = ContextVar(
            "sqlite_connection",
            default=None,
        )

    @property
    def connection(self) -> Connection:
        """Return the active transaction connection."""
        connection = self._connection.get()

        if connection is None:
            raise RuntimeError("No active transaction connection.")

        return connection

    def bind(self, connection: Connection) -> Token[Connection | None]:
        """Bind a connection to the current execution context."""
        if self._connection.get() is not None:
            raise RuntimeError("A transaction connection is already active.")

        return self._connection.set(connection)

    def reset(self, token: Token[Connection | None]) -> None:
        """Restore the previous connection context."""
        self._connection.reset(token)
