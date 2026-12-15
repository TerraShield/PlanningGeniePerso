# db/connection.py
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


class DatabaseConnectionManager:
    """Open SQLite connections with the application's shared configuration.

    Each context owns one connection and one transaction. The connection is
    committed on success, rolled back on failure, and always closed.
    """

    CONNECT_TIMEOUT_SECONDS = 15.0
    BUSY_TIMEOUT_MILLISECONDS = 15_000

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    @contextmanager
    def connect(self, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        conn = sqlite3.connect(
            self.db_path,
            timeout=self.CONNECT_TIMEOUT_SECONDS,
            check_same_thread=True,
        )

        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute(
                f"PRAGMA busy_timeout = {self.BUSY_TIMEOUT_MILLISECONDS};"
            )

            # journal_mode is persistent for the database file. Read it first
            # and change it only when necessary, rather than issuing a mode
            # change on every connection.
            journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            if str(journal_mode).upper() != "DELETE":
                journal_mode = conn.execute(
                    "PRAGMA journal_mode = DELETE;"
                ).fetchone()[0]
                if str(journal_mode).upper() != "DELETE":
                    raise sqlite3.OperationalError(
                        "Impossible d'activer le mode journal SQLite DELETE "
                        f"(mode obtenu : {journal_mode})."
                    )

            conn.execute("PRAGMA synchronous = FULL;")

            # Reserve the write lock before any business read when the caller
            # must perform a read-check-write sequence atomically.
            if immediate:
                conn.execute("BEGIN IMMEDIATE;")

            yield conn

            try:
                conn.commit()
            except BaseException:
                if conn.in_transaction:
                    conn.rollback()
                raise
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()
