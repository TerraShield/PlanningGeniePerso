"""Isolated HTTP benchmark server for PlanningGenie.

The benchmark owns its SQLite file. It must never point to the application DB.
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

BENCH_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BENCH_DIR / "data" / "bench.sqlite"
DB_PATH = Path(os.environ.get("BENCH_DB_PATH", str(DEFAULT_DB_PATH))).expanduser()

app = FastAPI(title="PlanningGenie HTTP benchmark", version="0.1.0")


class WriteRequest(BaseModel):
    operation_id: str = Field(min_length=1, max_length=200)
    worker_id: str = Field(min_length=1, max_length=100)
    payload: str = Field(default="benchmark", max_length=1000)


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = FULL")
    return conn


def _initialize() -> None:
    with _connection() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS benchmark_operations (
                operation_id TEXT PRIMARY KEY,
                worker_id TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (
                    strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                )
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_benchmark_operations_worker
            ON benchmark_operations(worker_id)
            """
        )


@contextmanager
def _connection() -> Iterator[sqlite3.Connection]:
    conn = _connect()
    try:
        yield conn
    finally:
        conn.close()


@app.on_event("startup")
def startup() -> None:
    _initialize()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/bench/write")
def write_operation(request: WriteRequest) -> dict[str, object]:
    conn: sqlite3.Connection | None = None
    try:
        with _connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO benchmark_operations
                    (operation_id, worker_id, payload)
                VALUES (?, ?, ?)
                """,
                (request.operation_id, request.worker_id, request.payload),
            )
            inserted = cursor.rowcount == 1
            conn.execute("COMMIT")
            return {
                "operation_id": request.operation_id,
                "inserted": inserted,
            }
    except sqlite3.Error as exc:
        if conn is not None:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        raise HTTPException(status_code=503, detail="SQLite write failed") from exc


@app.get("/bench/read")
def read_operation(
    operation_id: str | None = Query(default=None, max_length=200),
) -> dict[str, object]:
    try:
        with _connection() as conn:
            if operation_id:
                row = conn.execute(
                    """
                    SELECT operation_id, worker_id, payload, created_at
                    FROM benchmark_operations
                    WHERE operation_id = ?
                    """,
                    (operation_id,),
                ).fetchone()
                if row is None:
                    raise HTTPException(status_code=404, detail="Operation not found")
                return dict(row)

            row = conn.execute(
                """
                SELECT COUNT(*) AS operation_count,
                       MAX(created_at) AS latest_operation
                FROM benchmark_operations
                """
            ).fetchone()
            return dict(row)
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="SQLite read failed") from exc


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "bench.server:app",
        host=os.environ.get("BENCH_HOST", "127.0.0.1"),
        port=int(os.environ.get("BENCH_PORT", "8000")),
        workers=1,
    )
