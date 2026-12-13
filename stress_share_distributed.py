#!/usr/bin/env python3
"""Distributed SQLite/SMB stress test for multiple Windows computers.

Three explicit phases:
  1. --role init: create one shared test database and a synchronized start time.
  2. --role worker: run N local processes against that same database.
  3. --role finalize: aggregate every client, run integrity and crash-recovery checks.

Use only a dedicated test directory on the SMB share, never the business database.
"""
from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import os
import random
import sqlite3
import statistics
import sys
import time
import uuid
from pathlib import Path
from queue import Empty

BUSY_TIMEOUT_MS = 15_000
MAX_RETRIES = 8


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(
        db_path, timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA synchronous=FULL")
    mode = conn.execute("PRAGMA journal_mode").fetchone()[0].lower()
    if mode != "delete":
        conn.close()
        raise RuntimeError(f"Mode journal inattendu: {mode}; DELETE requis.")
    return conn


def is_busy(exc: sqlite3.OperationalError) -> bool:
    code = getattr(exc, "sqlite_errorcode", None)
    if code is not None and (code & 0xFF) in (
        sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED
    ):
        return True
    msg = str(exc).lower()
    return "database is locked" in msg or "database is busy" in msg


def begin_immediate(conn: sqlite3.Connection) -> int:
    busy = 0
    for attempt in range(MAX_RETRIES + 1):
        try:
            conn.execute("BEGIN IMMEDIATE")
            return busy
        except sqlite3.OperationalError as exc:
            if not is_busy(exc):
                raise
            busy += 1
            if attempt == MAX_RETRIES:
                raise
            time.sleep(min(0.05 * (2 ** attempt), 1.0) + random.uniform(0, 0.05))
    return busy


def db_path_for(share_dir: str, run_id: str) -> Path:
    return Path(share_dir) / f"planninggenie_distributed_{run_id}.sqlite"


def initialize(db_path: Path, run_id: str, duration: int, start_delay: int) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        raise FileExistsError(f"La base existe déjà: {db_path}. Choisir un autre --run-id.")
    conn = sqlite3.connect(str(db_path), timeout=BUSY_TIMEOUT_MS / 1000)
    try:
        conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        mode = conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower()
        if mode != "delete":
            raise RuntimeError(f"Impossible d'activer DELETE (mode={mode}).")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript("""
            CREATE TABLE run_metadata (
                id INTEGER PRIMARY KEY CHECK(id=1),
                run_id TEXT NOT NULL,
                start_epoch REAL NOT NULL,
                end_epoch REAL NOT NULL,
                duration_seconds INTEGER NOT NULL,
                created_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE counters (
                id INTEGER PRIMARY KEY CHECK(id=1),
                value INTEGER NOT NULL
            );
            INSERT INTO counters(id,value) VALUES(1,0);
            CREATE TABLE operations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                worker_id TEXT NOT NULL,
                created_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE worker_results (
                worker_id TEXT PRIMARY KEY,
                client_id TEXT NOT NULL,
                writes INTEGER NOT NULL,
                reads INTEGER NOT NULL,
                busy_events INTEGER NOT NULL,
                write_samples_json TEXT NOT NULL,
                read_samples_json TEXT NOT NULL,
                errors_json TEXT NOT NULL,
                finished_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE crash_probe (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                note TEXT NOT NULL
            );
        """)
        start_epoch = time.time() + start_delay
        conn.execute(
            "INSERT INTO run_metadata(id,run_id,start_epoch,end_epoch,duration_seconds) "
            "VALUES(1,?,?,?,?)",
            (run_id, start_epoch, start_epoch + duration, duration),
        )
        conn.commit()
    finally:
        conn.close()


def local_worker(db_path: str, worker_id: str, start_epoch: float,
                 end_epoch: float, output_queue) -> None:
    conn = connect(db_path)
    writes = reads = busy = 0
    write_samples: list[float] = []
    read_samples: list[float] = []
    errors: list[str] = []
    rng = random.Random(os.getpid() ^ time.time_ns())
    try:
        while time.time() < start_epoch:
            time.sleep(min(0.25, max(0.01, start_epoch - time.time())))
        while time.time() < end_epoch:
            started = time.perf_counter()
            try:
                busy += begin_immediate(conn)
                conn.execute("UPDATE counters SET value=value+1 WHERE id=1")
                conn.execute("INSERT INTO operations(worker_id) VALUES(?)", (worker_id,))
                conn.execute("COMMIT")
                writes += 1
                write_samples.append((time.perf_counter() - started) * 1000)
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
                conn.execute("SELECT value FROM counters WHERE id=1").fetchone()
                reads += 1
                read_samples.append((time.perf_counter() - started) * 1000)
            except Exception as exc:
                errors.append(f"read: {type(exc).__name__}: {exc}")
                break
            if rng.random() < 0.02:
                time.sleep(rng.uniform(0.001, 0.01))
    finally:
        conn.close()
        output_queue.put({
            "worker_id": worker_id, "writes": writes, "reads": reads, "busy": busy,
            "write_samples": write_samples, "read_samples": read_samples, "errors": errors,
        })


def run_worker(db_path: Path, client_id: str, processes_count: int) -> int:
    conn = connect(str(db_path))
    meta = conn.execute("SELECT * FROM run_metadata WHERE id=1").fetchone()
    conn.close()
    if not meta:
        raise RuntimeError("Métadonnées de test absentes; lancer --role init.")
    if time.time() >= meta["end_epoch"]:
        raise RuntimeError("La fenêtre de test est déjà terminée; réinitialiser avec un nouveau run-id.")
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    children = []
    for index in range(processes_count):
        worker_id = f"{client_id}:{index + 1}"
        p = ctx.Process(
            target=local_worker,
            args=(str(db_path), worker_id, meta["start_epoch"], meta["end_epoch"], q),
        )
        children.append(p)
    for p in children:
        p.start()

    results = []
    for _ in children:
        try:
            results.append(q.get(timeout=max(60, meta["end_epoch"] - time.time() + 180)))
        except Empty:
            print("ERREUR: délai dépassé en attente d'un processus local.", file=sys.stderr)
            break
    for p in children:
        p.join(timeout=20)
        if p.is_alive():
            p.terminate()
            p.join(timeout=10)

    conn = connect(str(db_path))
    try:
        for item in results:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """INSERT OR REPLACE INTO worker_results
                   (worker_id,client_id,writes,reads,busy_events,write_samples_json,
                    read_samples_json,errors_json)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (item["worker_id"], client_id, item["writes"], item["reads"],
                 item["busy"], json.dumps(item["write_samples"]),
                 json.dumps(item["read_samples"]), json.dumps(item["errors"])),
            )
            conn.execute("COMMIT")
    finally:
        conn.close()

    bad_exit = [p.exitcode for p in children if p.exitcode != 0]
    print(json.dumps({
        "client_id": client_id,
        "processes_requested": processes_count,
        "processes_returned": len(results),
        "worker_exitcodes": [p.exitcode for p in children],
        "writes_reported": sum(x["writes"] for x in results),
        "reads_reported": sum(x["reads"] for x in results),
        "errors": [e for x in results for e in x["errors"]],
    }, indent=2, ensure_ascii=False))
    return 0 if len(results) == processes_count and not bad_exit and not any(
        x["errors"] for x in results
    ) else 2


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(len(ordered) * p) - 1))]


def crash_child(db_path: str, ready) -> None:
    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO crash_probe(note) VALUES('rollback expected')")
        ready.set()
        while True:
            time.sleep(1)
    finally:
        conn.close()


def run_crash_test(db_path: Path, ctx) -> dict:
    conn = connect(str(db_path))
    before = conn.execute("SELECT COUNT(*) FROM crash_probe").fetchone()[0]
    conn.close()
    ready = ctx.Event()
    p = ctx.Process(target=crash_child, args=(str(db_path), ready))
    p.start()
    if not ready.wait(30):
        p.terminate()
        p.join(10)
        return {"passed": False, "reason": "Transaction de crash non atteinte."}
    p.terminate()
    p.join(15)
    if p.is_alive():
        p.kill()
        p.join(5)
    conn = connect(str(db_path))
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        after = conn.execute("SELECT COUNT(*) FROM crash_probe").fetchone()[0]
    finally:
        conn.close()
    return {
        "passed": integrity == "ok" and before == after,
        "integrity_check": integrity,
        "uncommitted_row_rolled_back": before == after,
        "process_exitcode": p.exitcode,
    }


def finalize(db_path: Path, max_p95: float | None) -> int:
    conn = connect(str(db_path))
    try:
        meta = conn.execute("SELECT * FROM run_metadata WHERE id=1").fetchone()
        rows = conn.execute("SELECT * FROM worker_results ORDER BY client_id,worker_id").fetchall()
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        actual_counter = conn.execute("SELECT value FROM counters WHERE id=1").fetchone()[0]
        actual_operations = conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0]
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0].lower()
    finally:
        conn.close()

    write_samples = [v for row in rows for v in json.loads(row["write_samples_json"])]
    read_samples = [v for row in rows for v in json.loads(row["read_samples_json"])]
    reported_writes = sum(row["writes"] for row in rows)
    reported_reads = sum(row["reads"] for row in rows)
    busy = sum(row["busy_events"] for row in rows)
    errors = [e for row in rows for e in json.loads(row["errors_json"])]
    clients = sorted({row["client_id"] for row in rows})
    crash = run_crash_test(db_path, mp.get_context("spawn"))

    report = {
        "run_id": meta["run_id"],
        "database": str(db_path),
        "duration_seconds": meta["duration_seconds"],
        "clients": clients,
        "client_count": len(clients),
        "processes_returned": len(rows),
        "writes_committed_reported": reported_writes,
        "writes_committed_in_database": actual_counter,
        "operations_rows": actual_operations,
        "lost_writes": reported_writes - actual_counter,
        "reads_reported": reported_reads,
        "busy_or_locked_events": busy,
        "write_latency_ms": {
            "count": len(write_samples), "p50": percentile(write_samples, 0.50),
            "p95": percentile(write_samples, 0.95),
            "max": max(write_samples) if write_samples else None,
            "mean": statistics.mean(write_samples) if write_samples else None,
        },
        "read_latency_ms": {
            "count": len(read_samples), "p95": percentile(read_samples, 0.95),
            "max": max(read_samples) if read_samples else None,
        },
        "journal_mode": journal_mode,
        "integrity_check": integrity,
        "crash_test": crash,
        "worker_errors": errors,
        "max_write_p95_ms_configured": max_p95,
    }
    report_path = db_path.with_suffix(".json")
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n===== RAPPORT DISTRIBUÉ =====")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    p95 = report["write_latency_ms"]["p95"]
    passed = (
        len(rows) >= 4 and len(clients) >= 2 and not errors\n        and reported_writes == actual_counter == actual_operations
        and integrity == "ok" and journal_mode == "delete" and crash["passed"]
        and (max_p95 is None or (p95 is not None and p95 <= max_p95))
    )
    print(f"\nRÉSULTAT TECHNIQUE : {'RÉUSSI' if passed else 'ÉCHOUÉ'}")
    print(f"Rapport : {report_path}")
    return 0 if passed else 2


def main() -> int:
    parser = argparse.ArgumentParser(description="Stress SQLite distribué sur partage SMB Windows.")
    parser.add_argument("--role", choices=("init", "worker", "finalize"), required=True)
    parser.add_argument("--share-dir", required=True, help="Chemin UNC du dossier de test.")
    parser.add_argument("--run-id", required=True, help="Identifiant identique sur tous les PC.")
    parser.add_argument("--client-id", default=None, help="Nom unique du PC/client pour --role worker.")
    parser.add_argument("--processes", type=int, default=2, help="Processus locaux pour --role worker.")
    parser.add_argument("--duration-seconds", type=int, default=300, help="Durée pour --role init.")
    parser.add_argument("--start-delay-seconds", type=int, default=90, help="Délai avant départ commun pour --role init.")
    parser.add_argument("--max-write-p95-ms", type=float, default=None)
    args = parser.parse_args()

    if args.processes < 1 or args.duration_seconds < 1 or args.start_delay_seconds < 10:
        parser.error("processes/duration doivent être positifs et start-delay >= 10 s.")
    db_path = db_path_for(args.share_dir, args.run_id)

    if args.role == "init":
        initialize(db_path, args.run_id, args.duration_seconds, args.start_delay_seconds)
        print(f"Base initialisée : {db_path}")
        print(f"Run ID : {args.run_id}")
        print(f"Début UTC epoch : {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(time.time() + args.start_delay_seconds))} UTC")
        print(f"Durée : {args.duration_seconds} secondes")
        print("Lance maintenant --role worker sur chaque PC avec le même --run-id.")
        return 0
    if not db_path.exists():
        parser.error(f"Base introuvable : {db_path}. Exécuter --role init en premier.")
    if args.role == "worker":
        client_id = args.client_id or os.environ.get("COMPUTERNAME") or f"client-{uuid.uuid4().hex[:6]}"
        return run_worker(db_path, client_id, args.processes)
    return finalize(db_path, args.max_write_p95_ms)


if __name__ == "__main__":
    mp.freeze_support()
    raise SystemExit(main())
