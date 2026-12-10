#!/usr/bin/env python3
"""Stress-test SQLite locking and durability on a real shared Windows folder.

Run this against a dedicated test directory on the target SMB/UNC share.
It creates its own database and never opens the PlanningGenie business database.
"""
from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import os
import random
import statistics
import sqlite3
import sys
import time
import uuid
from pathlib import Path
from queue import Empty


BUSY_TIMEOUT_MS = 15_000
MAX_RETRIES = 8


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(
        db_path,
        timeout=BUSY_TIMEOUT_MS / 1000,
        isolation_level=None,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA synchronous = FULL")
    mode = conn.execute("PRAGMA journal_mode").fetchone()[0].lower()
    if mode == "wal":
        conn.close()
        raise RuntimeError("La base est en mode WAL : test refusé sur partage réseau.")
    return conn


def is_busy(exc: sqlite3.OperationalError) -> bool:
    code = getattr(exc, "sqlite_errorcode", None)
    if code is not None:
        primary = code & 0xFF
        if primary in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return True
    message = str(exc).lower()
    return "database is locked" in message or "database is busy" in message


def begin_immediate_with_retry(conn: sqlite3.Connection) -> int:
    busy_count = 0
    for attempt in range(MAX_RETRIES + 1):
        try:
            conn.execute("BEGIN IMMEDIATE")
            return busy_count
        except sqlite3.OperationalError as exc:
            if not is_busy(exc):
                raise
            busy_count += 1
            if attempt >= MAX_RETRIES:
                raise
            delay = min(0.05 * (2 ** attempt), 1.0) + random.uniform(0, 0.05)
            time.sleep(delay)
    return busy_count


def initialize(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path), timeout=BUSY_TIMEOUT_MS / 1000)
    try:
        conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        mode = conn.execute("PRAGMA journal_mode = DELETE").fetchone()[0].lower()
        if mode != "delete":
            raise RuntimeError(f"Impossible d'activer journal_mode=DELETE (mode={mode}).")
        conn.execute("PRAGMA synchronous = FULL")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS counters (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                value INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO counters(id, value) VALUES (1, 0);

            CREATE TABLE IF NOT EXISTS operations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                worker_id INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS crash_probe (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                note TEXT NOT NULL
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


def worker(db_path: str, worker_id: int, deadline: float, result_queue) -> None:
    conn = connect(db_path)
    writes = 0
    reads = 0
    busy = 0
    write_latencies: list[float] = []
    read_latencies: list[float] = []
    errors: list[str] = []
    rng = random.Random(os.getpid() ^ time.time_ns())
    try:
        while time.monotonic() < deadline:
            started = time.perf_counter()
            try:
                busy += begin_immediate_with_retry(conn)
                conn.execute(
                    "UPDATE counters SET value = value + 1 WHERE id = 1"
                )
                conn.execute(
                    "INSERT INTO operations(worker_id) VALUES (?)", (worker_id,)
                )
                conn.execute("COMMIT")
                writes += 1
                write_latencies.append((time.perf_counter() - started) * 1000)
            except sqlite3.OperationalError as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                if is_busy(exc):
                    busy += 1
                else:
                    errors.append(f"write: {type(exc).__name__}: {exc}")
                    break
            except Exception as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                errors.append(f"write: {type(exc).__name__}: {exc}")
                break

            started = time.perf_counter()
            try:
                conn.execute("SELECT value FROM counters WHERE id = 1").fetchone()
                reads += 1
                read_latencies.append((time.perf_counter() - started) * 1000)
            except Exception as exc:
                errors.append(f"read: {type(exc).__name__}: {exc}")
                break

            if rng.random() < 0.02:
                time.sleep(rng.uniform(0.001, 0.01))
    finally:
        conn.close()
        result_queue.put({
            "worker_id": worker_id,
            "writes": writes,
            "reads": reads,
            "busy": busy,
            "write_latencies_ms": write_latencies,
            "read_latencies_ms": read_latencies,
            "errors": errors,
        })


def crash_during_transaction(db_path: str, ready_event) -> None:
    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO crash_probe(note) VALUES ('must be rolled back')")
        ready_event.set()
        while True:
            time.sleep(1)
    finally:
        conn.close()


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * p) - 1))
    return ordered[index]


def run_crash_test(db_path: Path, context) -> dict:
    conn = sqlite3.connect(str(db_path), timeout=BUSY_TIMEOUT_MS / 1000)
    before_counter = conn.execute("SELECT value FROM counters WHERE id=1").fetchone()[0]
    before_probe = conn.execute("SELECT COUNT(*) FROM crash_probe").fetchone()[0]
    conn.close()

    ready = context.Event()
    process = context.Process(target=crash_during_transaction, args=(str(db_path), ready))
    process.start()
    if not ready.wait(timeout=30):
        process.terminate()
        process.join(timeout=10)
        return {"passed": False, "reason": "Le processus n'a pas atteint sa transaction."}

    process.terminate()
    process.join(timeout=15)
    if process.is_alive():
        process.kill()
        process.join(timeout=5)

    # Reopen through SQLite after the ungraceful process termination.
    conn = sqlite3.connect(str(db_path), timeout=BUSY_TIMEOUT_MS / 1000)
    try:
        conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        after_counter = conn.execute("SELECT value FROM counters WHERE id=1").fetchone()[0]
        after_probe = conn.execute("SELECT COUNT(*) FROM crash_probe").fetchone()[0]
    finally:
        conn.close()

    return {
        "passed": integrity == "ok" and before_counter == after_counter and before_probe == after_probe,
        "integrity_check": integrity,
        "counter_unchanged": before_counter == after_counter,
        "uncommitted_row_rolled_back": before_probe == after_probe,
        "process_exitcode": process.exitcode,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Test de concurrence SQLite sur un partage Windows/SMB."
    )
    parser.add_argument("--share-dir", required=True, help="Dossier de test sur le partage UNC.")
    parser.add_argument("--processes", type=int, default=4)
    parser.add_argument("--duration-seconds", type=int, default=300)
    parser.add_argument("--run-id", default=None, help="Identifiant commun pour tracer le test.")
    parser.add_argument("--max-write-p95-ms", type=float, default=None, help="Seuil p95 d’écriture en ms (facultatif, à fixer ensemble).")
    parser.add_argument("--keep-db", action="store_true", help="Conserver la base de test après le rapport.")
    args = parser.parse_args()

    if args.processes < 1 or args.duration_seconds < 1:
        parser.error("--processes et --duration-seconds doivent être positifs.")

    share_dir = Path(args.share_dir)
    share_dir.mkdir(parents=True, exist_ok=True)
    run_id = args.run_id or time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8]
    db_path = share_dir / f"planninggenie_sqlite_stress_{run_id}.sqlite"

    if db_path.exists():
        parser.error(f"La base de test existe déjà : {db_path}. Choisir un autre --run-id.")

    print(f"Répertoire partagé : {share_dir}", flush=True)
    print(f"Base de test       : {db_path}", flush=True)
    print(f"Processus          : {args.processes}", flush=True)
    print(f"Durée              : {args.duration_seconds} s", flush=True)

    initialize(db_path)
    context = mp.get_context("spawn")
    result_queue = context.Queue()
    deadline = time.monotonic() + args.duration_seconds
    processes = [
        context.Process(target=worker, args=(str(db_path), worker_id, deadline, result_queue))
        for worker_id in range(args.processes)
    ]

    started = time.monotonic()
    for process in processes:
        process.start()

    results = []
    for _ in processes:
        try:
            results.append(result_queue.get(timeout=args.duration_seconds + 120))
        except Empty:
            print("ERREUR : délai dépassé en attente des résultats d'un processus.", file=sys.stderr)
            break

    for process in processes:
        process.join(timeout=30)
        if process.is_alive():
            process.terminate()
            process.join(timeout=10)

    elapsed = time.monotonic() - started
    all_write_latencies = [v for result in results for v in result["write_latencies_ms"]]
    all_read_latencies = [v for result in results for v in result["read_latencies_ms"]]
    total_writes = sum(result["writes"] for result in results)
    total_reads = sum(result["reads"] for result in results)
    total_busy = sum(result["busy"] for result in results)
    worker_errors = [error for result in results for error in result["errors"]]

    conn = sqlite3.connect(str(db_path), timeout=BUSY_TIMEOUT_MS / 1000)
    try:
        conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        actual_counter = conn.execute("SELECT value FROM counters WHERE id=1").fetchone()[0]
        actual_operations = conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0]
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0].lower()
    finally:
        conn.close()

    crash_result = run_crash_test(db_path, context)
    report = {
        "run_id": run_id,
        "database": str(db_path),
        "processes_requested": args.processes,
        "processes_returned": len(results),
        "duration_requested_seconds": args.duration_seconds,
        "duration_actual_seconds": round(elapsed, 3),
        "writes_committed_reported": total_writes,
        "writes_committed_in_database": actual_counter,
        "operations_rows": actual_operations,
        "lost_writes": total_writes - actual_counter,
        "reads": total_reads,
        "busy_or_locked_events": total_busy,
        "max_write_p95_ms_configured": args.max_write_p95_ms,
        "write_latency_ms": {
            "count": len(all_write_latencies),
            "p50": percentile(all_write_latencies, 0.50),
            "p95": percentile(all_write_latencies, 0.95),
            "max": max(all_write_latencies) if all_write_latencies else None,
            "mean": statistics.mean(all_write_latencies) if all_write_latencies else None,
        },
        "read_latency_ms": {
            "count": len(all_read_latencies),
            "p95": percentile(all_read_latencies, 0.95),
            "max": max(all_read_latencies) if all_read_latencies else None,
        },
        "journal_mode": journal_mode,
        "integrity_check": integrity,
        "crash_test": crash_result,
        "worker_errors": worker_errors,
        "worker_exitcodes": [p.exitcode for p in processes],
    }

    report_path = share_dir / f"planninggenie_sqlite_stress_{run_id}.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n===== RAPPORT =====")
    print(json.dumps(report, indent=2, ensure_ascii=False))

    passed = (
        len(results) == args.processes
        and all(code == 0 for code in report["worker_exitcodes"])
        and not worker_errors
        and total_writes == actual_counter == actual_operations
        and integrity == "ok"
        and journal_mode == "delete"
        and crash_result["passed"]
        and (args.max_write_p95_ms is None or (percentile(all_write_latencies, 0.95) is not None and percentile(all_write_latencies, 0.95) <= args.max_write_p95_ms))
    )
    print(f"\nRÉSULTAT TECHNIQUE : {'RÉUSSI' if passed else 'ÉCHOUÉ'}")
    print(f"Rapport : {report_path}")

    if not args.keep_db:
        # Keep the database by default on failure for diagnosis.
        if passed:
            for suffix in ("", "-journal"):
                candidate = Path(str(db_path) + suffix)
                if candidate.exists():
                    candidate.unlink()
    return 0 if passed else 2


if __name__ == "__main__":
    mp.freeze_support()
    raise SystemExit(main())
