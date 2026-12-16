#!/usr/bin/env python3
r"""
PlanningGenie - benchmark SQLite local vs SMB.

Creates a fresh database for each run, launches N independent worker processes,
and measures BEGIN IMMEDIATE, SQL work, COMMIT, and total transaction latency.

Example (PowerShell):
  python .\benchmark_sqlite_access.py --mode local --db-path "D:\PlanningGenieBenchmark\local_1.sqlite" --workers 1 --duration-seconds 300
  python .\benchmark_sqlite_access.py --mode smb   --db-path "\\localhost\PlanningGenie\_sqlite_test\smb_1.sqlite" --workers 1 --duration-seconds 300

Use a distinct --db-path for every run. Existing databases are never overwritten.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import random
import sqlite3
import statistics
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


BUSY_TIMEOUT_MS = 15_000
MAX_RETRIES = 8
SCHEMA = """
CREATE TABLE counters (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    value INTEGER NOT NULL
);
INSERT INTO counters(id, value) VALUES (1, 0);

CREATE TABLE operations (
    operation_id TEXT PRIMARY KEY,
    worker_id INTEGER NOT NULL,
    created_utc TEXT NOT NULL
);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(
        db_path,
        timeout=BUSY_TIMEOUT_MS / 1000,
        isolation_level=None,
    )
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA synchronous=FULL")
    mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
    if mode != "delete":
        conn.close()
        raise RuntimeError(f"Journal mode inattendu : {mode!r}")
    return conn


def is_busy_error(exc: sqlite3.OperationalError) -> bool:
    code = getattr(exc, "sqlite_errorcode", None)
    if code is not None:
        base_code = code & 0xFF
        if base_code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return True
    message = str(exc).lower()
    return "locked" in message or "busy" in message


def begin_immediate(conn: sqlite3.Connection) -> tuple[float, int]:
    started = time.perf_counter()
    busy_events = 0
    for attempt in range(MAX_RETRIES + 1):
        try:
            conn.execute("BEGIN IMMEDIATE")
            return (time.perf_counter() - started) * 1000, busy_events
        except sqlite3.OperationalError as exc:
            if not is_busy_error(exc):
                raise
            busy_events += 1
            if attempt >= MAX_RETRIES:
                raise
            delay = min(0.05 * (2 ** attempt), 1.0) + random.uniform(0, 0.05)
            time.sleep(delay)
    raise RuntimeError("Échec inattendu de BEGIN IMMEDIATE")


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((len(ordered) * p + 0.999999)) - 1))
    return ordered[index]


def summarize(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "min_ms": None, "median_ms": None,
                "p95_ms": None, "p99_ms": None, "max_ms": None,
                "mean_ms": None}
    return {
        "count": len(values),
        "min_ms": min(values),
        "median_ms": statistics.median(values),
        "p95_ms": percentile(values, 0.95),
        "p99_ms": percentile(values, 0.99),
        "max_ms": max(values),
        "mean_ms": statistics.mean(values),
    }


def worker(
    worker_id: int,
    db_path: str,
    start_event: Any,
    stop_at: Any,
    result_queue: Any,
) -> None:
    metrics: dict[str, Any] = {
        "worker_id": worker_id,
        "pid": os.getpid(),
        "writes": 0,
        "busy_events": 0,
        "begin_ms": [],
        "sql_ms": [],
        "commit_ms": [],
        "transaction_ms": [],
        "errors": [],
    }
    conn: sqlite3.Connection | None = None
    try:
        conn = connect(db_path)
        start_event.wait()
        while time.perf_counter() < stop_at.value:
            operation_id = f"{worker_id}-{uuid.uuid4().hex}"
            transaction_started = time.perf_counter()
            try:
                begin_ms, busy = begin_immediate(conn)
                metrics["busy_events"] += busy
                metrics["begin_ms"].append(begin_ms)

                sql_started = time.perf_counter()
                conn.execute("UPDATE counters SET value = value + 1 WHERE id = 1")
                conn.execute(
                    "INSERT INTO operations(operation_id, worker_id, created_utc) VALUES (?, ?, ?)",
                    (operation_id, worker_id, utc_now()),
                )
                sql_ms = (time.perf_counter() - sql_started) * 1000
                metrics["sql_ms"].append(sql_ms)

                commit_started = time.perf_counter()
                conn.execute("COMMIT")
                commit_ms = (time.perf_counter() - commit_started) * 1000
                metrics["commit_ms"].append(commit_ms)
                metrics["transaction_ms"].append(
                    (time.perf_counter() - transaction_started) * 1000
                )
                metrics["writes"] += 1
            except Exception as exc:
                try:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                except Exception:
                    pass
                metrics["errors"].append(
                    f"{type(exc).__name__}: {exc}"
                )
                # Do not silently hide persistent I/O or locking errors.
                break
    except Exception as exc:
        metrics["errors"].append(f"{type(exc).__name__}: {exc}")
    finally:
        if conn is not None:
            conn.close()
        result_queue.put(metrics)


def initialize_database(db_path: str) -> None:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError(
            f"La base existe déjà et ne sera pas écrasée : {db_path}"
        )
    conn = sqlite3.connect(db_path, isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        conn.executescript(SCHEMA)
    finally:
        conn.close()


def run_benchmark(args: argparse.Namespace) -> dict[str, Any]:
    initialize_database(args.db_path)

    ctx = mp.get_context("spawn")
    start_event = ctx.Event()
    stop_at = ctx.Value("d", 0.0)
    result_queue = ctx.Queue()
    processes = [
        ctx.Process(
            target=worker,
            args=(i + 1, args.db_path, start_event, stop_at, result_queue),
            name=f"sqlite-benchmark-worker-{i + 1}",
        )
        for i in range(args.workers)
    ]

    for process in processes:
        process.start()

    # Allow every worker to open its own connection before starting the clock.
    time.sleep(2)
    start_monotonic = time.perf_counter()
    stop_at.value = start_monotonic + args.duration_seconds
    start_event.set()

    # Drain worker results BEFORE join(). Each worker returns potentially
    # thousands of latency samples; joining first can deadlock when the
    # multiprocessing.Queue pipe fills while the child feeder thread flushes.
    worker_results: list[dict[str, Any]] = []
    result_timeout = args.duration_seconds + 240
    for _ in processes:
        try:
            worker_results.append(result_queue.get(timeout=result_timeout))
        except Exception:
            worker_results.append({
                "worker_id": None,
                "errors": ["Aucun résultat reçu du processus dans le délai imparti"],
                "writes": 0,
                "busy_events": 0,
                "begin_ms": [],
                "sql_ms": [],
                "commit_ms": [],
                "transaction_ms": [],
            })

    for process in processes:
        process.join(30)

    alive = [p for p in processes if p.is_alive()]
    for process in alive:
        process.terminate()
        process.join()

    conn = sqlite3.connect(args.db_path)
    try:
        actual_writes = int(conn.execute(
            "SELECT COUNT(*) FROM operations"
        ).fetchone()[0])
        counter = int(conn.execute(
            "SELECT value FROM counters WHERE id = 1"
        ).fetchone()[0])
        integrity = str(conn.execute("PRAGMA integrity_check").fetchone()[0])
        journal_mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
    finally:
        conn.close()

    def combined(key: str) -> list[float]:
        return [float(v) for result in worker_results for v in result.get(key, [])]

    reported_writes = sum(int(r.get("writes", 0)) for r in worker_results)
    errors = [e for r in worker_results for e in r.get("errors", [])]
    elapsed = args.duration_seconds

    result = {
        "run_id": args.run_id,
        "mode": args.mode,
        "database": args.db_path,
        "started_utc": utc_now(),
        "duration_seconds": args.duration_seconds,
        "workers": args.workers,
        "python_version": sys.version,
        "sqlite_version": sqlite3.sqlite_version,
        "busy_timeout_ms": BUSY_TIMEOUT_MS,
        "max_retries": MAX_RETRIES,
        "journal_mode": journal_mode,
        "worker_process_exitcodes": [p.exitcode for p in processes],
        "worker_results": worker_results,
        "reported_writes": reported_writes,
        "database_operations": actual_writes,
        "counter_value": counter,
        "lost_or_unaccounted_writes": reported_writes - actual_writes,
        "integrity_check": integrity,
        "busy_events": sum(int(r.get("busy_events", 0)) for r in worker_results),
        "errors": errors,
        "throughput_writes_per_second": reported_writes / elapsed,
        "latency_ms": {
            "begin_immediate": summarize(combined("begin_ms")),
            "sql": summarize(combined("sql_ms")),
            "commit": summarize(combined("commit_ms")),
            "transaction_total": summarize(combined("transaction_ms")),
        },
        "passed_integrity_and_accounting": (
            integrity == "ok"
            and journal_mode == "delete"
            and reported_writes == actual_writes == counter
            and not errors
            and not alive
        ),
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark SQLite sur disque local ou partage SMB."
    )
    parser.add_argument("--mode", choices=("local", "smb"), required=True)
    parser.add_argument("--db-path", required=True)
    parser.add_argument("--workers", type=int, choices=(1, 4), required=True)
    parser.add_argument("--duration-seconds", type=int, default=300)
    parser.add_argument("--run-id", default=None)
    args = parser.parse_args()

    if args.duration_seconds < 10:
        parser.error("--duration-seconds doit être >= 10")
    args.run_id = args.run_id or (
        f"{args.mode}_{args.workers}w_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    )

    print(f"Mode       : {args.mode}")
    print(f"Base       : {args.db_path}")
    print(f"Workers    : {args.workers}")
    print(f"Durée      : {args.duration_seconds} s")
    print(f"Python     : {sys.version.split()[0]}")
    print(f"SQLite     : {sqlite3.sqlite_version}")
    print("Initialisation et démarrage…", flush=True)

    try:
        result = run_benchmark(args)
    except Exception as exc:
        print(f"ÉCHEC : {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    output_path = Path(args.db_path + ".result.json")
    output_path.write_text(
        json.dumps(result, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print("\n=== RÉSULTAT ===")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print(f"\nRapport JSON : {output_path}")
    return 0 if result["passed_integrity_and_accounting"] else 1


if __name__ == "__main__":
    mp.freeze_support()
    raise SystemExit(main())
