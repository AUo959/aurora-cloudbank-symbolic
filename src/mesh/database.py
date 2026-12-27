"""Where the mesh keeps its record: a local SQLite file, or a hosted Postgres database."""

from __future__ import annotations

import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Protocol, Sequence, Union

DATABASE_URL_VARIABLE = "MESH_DATABASE_URL"
POSTGRES_WRITE_LOCK = 7_237_401  # Any fixed number: every mesh server takes the same lock before it writes.
POSTGRES_POOL_SIZE = 5

Arguments = Union[Sequence[Any], Mapping[str, Any]]
Row = Dict[str, Any]


class Result(Protocol):
    """What a statement returned."""

    rowcount: int

    def fetchall(self) -> List[Any]:
        """Return every row."""


class Transaction(Protocol):
    """Statements that are saved together or not at all."""

    def execute(self, sql: str, args: Arguments = (), /) -> Result:
        """Run one statement. SQL uses SQLite's `?` and `:name` placeholders."""


class Database(Protocol):
    """The few operations the mesh stores need."""

    def create(self, schema: str) -> None:
        """Create missing tables. `{serial}` and `{view}` stand for the engine's own wording."""

    def read(self, sql: str, args: Arguments = ()) -> List[Row]:
        """Return rows."""

    def write(self) -> Any:
        """Open a transaction. Only one runs at a time, on every server."""

    def close(self) -> None:
        """Release the connection."""


class SqliteDatabase:
    """One local file, for a mesh that runs as one process."""

    def __init__(self, path: Path) -> None:
        """Open the file, creating it on first use."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(str(path), check_same_thread=False)
        self._connection.row_factory = sqlite3.Row

    def create(self, schema: str) -> None:
        """Create missing tables."""
        with self._lock, self._connection:
            self._connection.executescript(
                schema.format(serial="INTEGER PRIMARY KEY AUTOINCREMENT", view="CREATE VIEW IF NOT EXISTS")
            )

    def read(self, sql: str, args: Arguments = ()) -> List[Row]:
        """Return rows."""
        with self._lock:
            return [dict(row) for row in self._connection.execute(sql, args).fetchall()]

    @contextmanager
    def write(self) -> Iterator[Transaction]:
        """Open a transaction."""
        with self._lock, self._connection:
            yield self._connection

    def close(self) -> None:
        """Close the file."""
        with self._lock:
            self._connection.close()


@lru_cache(maxsize=256)
def postgres_sql(sql: str) -> str:
    """Rewrite SQLite placeholders for Postgres. Mesh SQL has no quoted `?`, `:` or `%`."""
    return re.sub(r":(\w+)", r"%(\1)s", sql.replace("?", "%s"))


class _PostgresTransaction:
    def __init__(self, connection: Any) -> None:
        self._connection = connection

    def execute(self, sql: str, args: Arguments = (), /) -> Result:
        return self._connection.execute(postgres_sql(sql), args)


class PostgresDatabase:
    """A hosted database, for a mesh whose servers come and go."""

    def __init__(self, url: str) -> None:
        """Connect to the database the URL names."""
        from psycopg import ClientCursor
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        # A hosted pooler may not keep prepared statements, and may drop a connection that was idle.
        self._pool = ConnectionPool(
            url,
            min_size=0,
            max_size=POSTGRES_POOL_SIZE,
            check=ConnectionPool.check_connection,
            kwargs={"row_factory": dict_row, "cursor_factory": ClientCursor, "prepare_threshold": None},
            open=True,
        )

    def create(self, schema: str) -> None:
        """Create missing tables."""
        with self.write() as transaction:
            transaction.execute(
                schema.format(
                    serial="BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY", view="CREATE OR REPLACE VIEW"
                )
            )

    def read(self, sql: str, args: Arguments = ()) -> List[Row]:
        """Return rows."""
        with self._pool.connection() as connection:
            return connection.execute(postgres_sql(sql), args).fetchall()

    @contextmanager
    def write(self) -> Iterator[Transaction]:
        """Open a transaction. The lock keeps message numbers in the order readers see them."""
        with self._pool.connection() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(%s)", (POSTGRES_WRITE_LOCK,))
            yield _PostgresTransaction(connection)

    def close(self) -> None:
        """Close the connections."""
        self._pool.close()


def hosted_url(environ: Optional[Mapping[str, str]] = None) -> str:
    """Return the hosted database's URL, or an empty string when the mesh keeps local files."""
    return (os.environ if environ is None else environ).get(DATABASE_URL_VARIABLE, "").strip()


def open_database(path: Path) -> Database:
    """Open the hosted database when one is configured, else the local file."""
    url = hosted_url()
    return PostgresDatabase(url) if url else SqliteDatabase(path)
